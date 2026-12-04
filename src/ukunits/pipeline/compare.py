"""Step D: compare each group's latest units with its prior year's, then verify every citation."""

from __future__ import annotations

import logging
from pathlib import Path

from ..compare.changes import compare
from ..documents.loader import by_sha
from ..domain.changes import UnitChange
from ..domain.units import UnitExtraction
from ..evidence.resolver import CitationError, Resolver
from .filings import group_filings

log = logging.getLogger(__name__)


def run(
    extracted: dict,
    located: dict,
    manifest_docs: list[dict],
    text_dir: Path,
    group_ids: set[int] | None = None,
    layout_dir: Path | None = None,
) -> dict:
    # second readings too: an unchanged unit is cited by step C's evidence, which may quote a second reading
    load = by_sha(manifest_docs, text_dir, layout_dir)
    resolver = Resolver(load)
    by_path = {d["path"]: UnitExtraction.model_validate(d) for d in extracted["documents"]}
    segment_notes = {(d["doc_sha256"], p["page"]) for d in located["documents"] for p in d["pages"]
                     if p["selected"] and p["role"] == "segment_note"}  # fmt: skip
    out = []
    for gid, f in sorted(group_filings(manifest_docs).items()):
        if group_ids is not None and gid not in group_ids:
            continue
        latest, prior = f["latest"], f["prior"]
        record = {"group_id": gid, "source": f["source"], "latest_path": latest["path"],
                  "prior_path": prior["path"] if prior else None, "flags": list(f["flags"]), "changes": []}  # fmt: skip
        if prior is None or latest["path"] not in by_path or prior["path"] not in by_path:
            record["flags"].append("not_compared: a year was not extracted")
            out.append(record)
            continue
        drafts = compare(by_path[latest["path"]].units, by_path[prior["path"]].units,
                         load(latest["sha256"]), load(prior["sha256"]), segment_notes)  # fmt: skip
        for c in drafts:
            evidence, flags = [], list(c.flags)
            for cite in c.citations:
                try:
                    evidence.append(resolver.resolve(cite))
                except CitationError as e:
                    flags.append(f"bad_citation:{e}")
            record["changes"].append(UnitChange(kind=c.kind, from_=c.from_, to=c.to, evidence=evidence,
                                                flags=flags).model_dump(by_alias=True))  # fmt: skip
        out.append(record)
        log.info(
            "group %s: %s",
            gid,
            [(c["kind"], c["from"], c["to"]) for c in record["changes"] if c["kind"] != "unchanged"],
        )
    return {"groups": out}
