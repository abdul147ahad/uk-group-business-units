"""Step E: the five dimensions for every unit of each group's latest filing, every answer cited."""

from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from ..documents.loader import by_sha
from ..domain.units import UnitExtraction
from ..enrich.cues import NOT_STATED
from ..enrich.enricher import enrich
from ..enrich.passages import PassageReader
from ..enrich.selector import Checker, SentenceSelector
from ..evidence.resolver import CitationError, Resolver
from .filings import group_filings

log = logging.getLogger(__name__)


def run(
    extracted: dict,
    located: dict,
    manifest_docs: list[dict],
    groups: dict[int, str],
    text_dir: Path,
    group_ids: set[int] | None = None,
    selector: SentenceSelector | None = None,
    reader: PassageReader | None = None,
    checker: Checker | None = None,
    layout_dir: Path | None = None,
    parallel: int = 1,
) -> dict:
    # layout readings loaded so a unit's evidence cut from a second reading (step C cites those lines)
    # resolves here too; step E's own sentence search still reads the primary text
    load = by_sha(manifest_docs, text_dir, layout_dir)
    resolver = Resolver(load)
    by_path = {d["path"]: UnitExtraction.model_validate(d) for d in extracted["documents"]}
    overview = {
        d["path"]: tuple(sorted(p["page"] for p in d["pages"] if p["selected"] and p["role"] == "business_description"))
        for d in located["documents"]
    }

    def one(item: tuple[int, dict]) -> dict | None:
        gid, f = item
        if (group_ids is not None and gid not in group_ids) or f["latest"]["path"] not in by_path:
            return None
        doc = load(f["latest"]["sha256"])
        units = by_path[f["latest"]["path"]].units
        answers = enrich(
            doc,
            units,
            overview.get(f["latest"]["path"], ()),
            selector,
            groups.get(gid, ""),
            reader,
            checker,
        )
        record = {"group_id": gid, "path": f["latest"]["path"], "units": []}
        for unit in units:
            dims = {}
            for a in answers[unit.name]:
                entry = {
                    "answer": NOT_STATED,
                    "evidence": None,
                    "method": a.method,
                    "score": round(a.score, 2),
                    "flags": [],
                }
                if a.citation is not None:
                    try:
                        ev = resolver.resolve(a.citation)
                        entry.update(answer=ev.display_quote, evidence=ev.model_dump())
                    except CitationError as e:
                        entry["flags"].append(f"bad_citation:{e}")
                dims[a.dimension] = entry
            record["units"].append({"name": unit.name, "dimensions": dims})
        stated = sum(d["evidence"] is not None for u in record["units"] for d in u["dimensions"].values())
        log.info("group %s: %d of %d answers stated", gid, stated, 5 * len(units))
        return record

    with ThreadPoolExecutor(max(1, parallel)) as pool:  # groups are independent; order kept
        out = [r for r in pool.map(one, sorted(group_filings(manifest_docs).items())) if r is not None]
    return {"groups": out}
