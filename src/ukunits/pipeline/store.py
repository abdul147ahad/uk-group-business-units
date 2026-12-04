"""Step F: store one run's results (steps B-E) in Postgres, as a new run beside the old ones."""

from __future__ import annotations

import json
import logging
from pathlib import Path

import psycopg

from ..store.loader import Loader, apply_schema
from .filings import group_filings

log = logging.getLogger(__name__)


def code_version(root: Path) -> str:
    """The git commit the code is at, read from .git (git itself is not in the container)."""
    head = root / ".git" / "HEAD"
    if not head.exists():
        return "no-git"
    ref = head.read_text().strip()
    if ref.startswith("ref: "):
        target = root / ".git" / ref[5:]
        return target.read_text().strip()[:12] if target.exists() else "uncommitted"
    return ref[:12]


def export_search_entries(conn: psycopg.Connection, path: Path) -> int:
    """The vector database's input: one entry per current unit (bu.unit_search_entry), keyed by the
    stable unit_id so a newer version replaces the old entry instead of adding a duplicate."""
    rows = conn.execute(
        """SELECT unit_id, version_id, group_company_number, shown_under_company_number, name, text_to_embed
           FROM bu.unit_search_entry ORDER BY group_company_number, name"""
    ).fetchall()
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w") as fh:
        for unit_id, version_id, group, shown_under, name, text in rows:
            fh.write(json.dumps({"id": str(unit_id), "text": text, "metadata": {
                "kind": "business_unit", "version_id": version_id, "group_company_number": group,
                "shown_under_company_number": shown_under, "name": name}}) + "\n")  # fmt: skip
    return len(rows)


def run(conn: psycopg.Connection, groups: list[dict], manifest_docs: list[dict], extracted: dict, changes: dict,
        enriched: dict, *, version: str, llm_model: str | None, group_ids: set[int] | None = None) -> dict:  # fmt: skip
    apply_schema(conn)
    extractor = ", ".join(sorted({d["extractor"] for d in extracted["documents"] if d.get("extractor")})) or "none"
    loader = Loader.start_run(conn, version, extractor, llm_model)
    filings = group_filings(manifest_docs)
    ext = {d["path"]: d for d in extracted["documents"]}
    chg = {g["group_id"]: g for g in changes.get("groups", [])}
    enr = {g["group_id"]: g for g in enriched.get("groups", [])}
    stored = 0
    for g in groups:
        gid, number = g["id"], g["company_number"]
        if (group_ids is not None and gid not in group_ids) or gid not in filings:
            continue
        loader.company(number, g["name"])
        f = filings[gid]
        latest_id = loader.filing(f["latest"], number)
        prior_id = loader.filing(f["prior"], number) if f["prior"] else None
        latest = ext.get(f["latest"]["path"])
        prior = ext.get(f["prior"]["path"]) if f["prior"] else None
        flags = list(f["flags"])
        if latest is None:
            loader.group_result(number, latest_id, prior_id, "none_found", "latest accounts not extracted", flags)
            continue

        prior_ids: dict[str, str] = {}
        if prior:  # prior year first: the latest year inherits identities from it
            for u in prior["units"]:
                prior_ids[u["name"]] = loader.unit(number, u["name"])
                loader.version(prior_ids[u["name"]], prior_id, u)
            loader.excluded(prior_id, prior["excluded"])

        latest_ids: dict[str, str] = {}
        group_changes = chg.get(gid, {}).get("changes", [])
        for c in group_changes:
            if c["kind"] in ("unchanged", "renamed"):  # same unit: the new name becomes an alias
                uid = prior_ids.get(c["from"][0]) or loader.unit(number, c["from"][0])
                for name in c["to"]:
                    loader.alias(number, name, uid)
                    latest_ids[name] = uid
        dims = {u["name"]: u["dimensions"] for u in enr.get(gid, {}).get("units", [])}
        for u in latest["units"]:
            uid = latest_ids.get(u["name"]) or loader.unit(number, u["name"])  # added, split or merged: new
            latest_ids[u["name"]] = uid
            version_id = loader.version(uid, latest_id, u)
            if u["name"] in dims:
                loader.dimensions(version_id, latest_id, dims[u["name"]])
        loader.excluded(latest_id, latest["excluded"])

        if prior_id is not None:
            for c in group_changes:
                from_ids = [prior_ids.get(n) or loader.unit(number, n) for n in c["from"]]
                to_ids = [latest_ids.get(n) or loader.unit(number, n) for n in c["to"]]
                loader.change(number, prior_id, latest_id, c, from_ids, to_ids)

        basis = latest["reporting_basis"]
        reason = "; ".join(latest["flags"]) if basis == "none_found" else None
        loader.group_result(number, latest_id, prior_id, basis, reason, flags + latest["flags"])
        stored += 1
        log.info("group %s: %d units stored", gid, len(latest["units"]))
    return {"run_id": loader.run_id, "groups": stored}
