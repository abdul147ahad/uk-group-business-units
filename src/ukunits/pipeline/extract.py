"""Step C: extract units from the located pages of every document, then verify every citation.

The extractor is chosen by name from the registry; its draft goes through `finalise`, which
resolves each citation to the exact text of our page and drops any unit left without evidence.
"""

from __future__ import annotations

import json
import logging
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from ..documents.loader import by_sha
from ..domain.units import BusinessUnit
from ..evidence.resolver import Resolver
from ..extract import model as _model  # noqa: F401  (registers "model")
from ..extract import registry
from ..extract.checks import check, group_brand, problems
from ..extract.finalise import finalise
from ..extract.rules import extractor as _rules  # noqa: F401  (registers "rules")
from ..locate.locator import LocatedDocument
from ..names import same

log = logging.getLogger(__name__)


def _json(text: str) -> dict:
    try:
        return json.loads(text)
    except ValueError:
        return {}


def one_unit_for_regions(result, group_name: str):
    """Rule 3, last case: every segment is an area and the pages name no parts, even on a second look:
    the group is one unit, named after it, cited where the segment note lists the areas."""
    region = next((x for x in result.excluded if x.evidence and "region" in (x.reason or "")), None)
    if region is None:
        return result
    unit = BusinessUnit(name=group_brand(group_name), description="", basis="business_line",
                        evidence=region.evidence[:1])  # fmt: skip
    flag = "review: segments are all areas; the group as one unit (rule 3)"
    return result.model_copy(update={"units": [unit], "reporting_basis": "geography_only",
                                     "flags": [*result.flags, flag]})  # fmt: skip


def run(
    located_docs: list[dict],
    manifest_docs: list[dict],
    groups: dict[int, str],
    text_dir: Path,
    layout_dir: Path,
    extractor_name: str = "rules",
    client=None,
    parallel: int = 1,
) -> dict:
    """extractor_name "model" needs `client`; its units are checked by code, with the rules extractor as a second
    opinion (disagreement is flagged for review, never merged)."""
    load = by_sha(manifest_docs, text_dir, layout_dir)
    resolver = Resolver(load)
    extractor = registry.build(extractor_name, client=client)
    rules = registry.build("rules") if extractor_name != "rules" else None
    # latest filings first; a prior filing is read with its filer's latest unit names as a reference.
    # Filings of one role are independent, so `parallel` of them are read at once (the model server batches
    # them: 1.6x on step C with 4, measured); output order is unchanged.
    filer = {m["path"]: m.get("filer_company_number") for m in manifest_docs}
    latest_names: dict[tuple, list[str]] = {}

    def one(d: dict) -> dict | None:
        doc = load(d["doc_sha256"])
        if doc is None:
            return None
        located = LocatedDocument.model_validate(d)
        pair = (d["group_id"], filer.get(d["path"]))
        reference = latest_names.get(pair) if d["role"] == "prior" else None
        kw = {"reference": reference} if reference else {}
        result = finalise(extractor.extract(doc, located, groups[d["group_id"]], **kw), resolver)
        if rules is not None:
            name = groups[d["group_id"]]
            second = finalise(rules.extract(doc, located, name), resolver)
            result = check(result, name, second)
            second_look = hasattr(extractor, "revise") and getattr(extractor, "second_look", True)
            if (issues := problems(result)) and second_look:  # one second look
                answer = next((_json(f[8:]) for f in result.flags if f.startswith("answer: ")), {})
                retry = check(finalise(extractor.revise(doc, located, name, answer, issues, **kw), resolver), name,
                              second)  # fmt: skip
                # a second look that drops units which passed the checks (business segments of a mixed
                # group) is not better, even with fewer problems
                lost = [u.name for u in result.units if not any(same(u.name, r.name) for r in retry.units)]
                if (len(problems(retry)) < len(issues) and not lost) or (retry.units and not result.units):
                    result = retry
                else:
                    result = result.model_copy(update={"flags": [*result.flags, "second look did not help"]})
            if not result.units and any(f.startswith("region_moved_to_excluded:") for f in result.flags):
                result = one_unit_for_regions(result, name)
            # the model's raw answer was kept only for the second look
            result = result.model_copy(update={"flags": [f for f in result.flags if not f.startswith("answer: ")]})
        log.info(
            "%s %s: %s %s", d["role"], groups[d["group_id"]], result.reporting_basis, [u.name for u in result.units]
        )
        return {"group_id": d["group_id"], "role": d["role"], "path": d["path"], **result.model_dump()}

    out = []
    for role in ("latest", "prior"):
        batch = [d for d in located_docs if (d["role"] == "latest") == (role == "latest")]
        with ThreadPoolExecutor(max(1, parallel)) as pool:
            done = [r for r in pool.map(one, batch) if r is not None]
        if role == "latest":
            for r in done:
                if r["units"]:
                    latest_names[(r["group_id"], filer.get(r["path"]))] = [u["name"] for u in r["units"]]
        out += done
    return {"documents": out}
