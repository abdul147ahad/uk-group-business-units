"""Phase 1: download the filings chosen in recon and record each document's format.

Idempotent: documents already in the manifest with a file on disk are not fetched again.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from pathlib import Path

from ..companies_house.client import CompaniesHouse, DownloadRejected
from ..documents import formats, security

log = logging.getLogger(__name__)

FILING_FIELDS = ("role", "made_up_date", "filed_on", "transaction_id", "description", "document_metadata")

# Prefer iXBRL when offered: exact text and tagged facts, no OCR.
# A zip is a filing package (e.g. an ESEF annual report): used only when nothing else is offered, and only
# its iXBRL report is read (documents/package.py).
FORMAT_PREFERENCE = (("application/xhtml+xml", "xhtml"), ("application/pdf", "pdf"), ("application/zip", "zip"))


def pick_format(meta: dict) -> tuple[str, str]:
    offered = meta.get("resources") or {}
    for mime, kind in FORMAT_PREFERENCE:
        if mime in offered:
            return mime, kind
    raise DownloadRejected(f"no supported format offered: {sorted(offered)}")


def jobs_for(rec: dict) -> list[dict]:
    """Every filing to download for one recon record (table entity + any higher parent)."""
    g = rec["group"]
    sources = [("table_entity", g["company_number"], rec.get("selected_filings", []))]
    if hp := rec.get("higher_parent_filings"):
        sources.append(("higher_parent", hp["company_number"], hp["selected_filings"]))
    return [
        {
            "group_id": g["id"],
            "group_name": g["name"],
            "company_number": g["company_number"],
            "source": source,
            "filer_company_number": filer,
            **{k: f[k] for k in FILING_FIELDS},
            "pages_declared": f["pages"],
        }
        for source, filer, filings in sources
        for f in filings
    ]


def download_one(ch: CompaniesHouse, job: dict, raw_dir: Path, root: Path, max_bytes: int) -> dict:
    """Network step: fetch the document and record where it is and its fingerprint."""
    meta = ch.document_metadata(job["document_metadata"]) or {}
    mime, kind = pick_format(meta)
    dest = raw_dir / job["filer_company_number"] / f"{job['made_up_date']}__{job['transaction_id']}.{kind}"
    dl = ch.download(job["document_metadata"], mime, dest, max_bytes)
    return {
        "formats_offered": sorted(meta.get("resources") or {}),
        "kind": kind,
        "path": str(dest.relative_to(root)),
        "bytes": dl.size,
        "sha256": dl.sha256,
        "served_content_type": dl.content_type,
        "downloaded_at": datetime.now(UTC).isoformat(timespec="seconds"),
    }


def describe(path: Path, kind: str) -> dict:
    """Local step: security checks, then format classification. Rejected files are deleted."""
    try:
        scan = security.check(path, kind)
    except ValueError:
        path.unlink(missing_ok=True)
        raise
    return {**formats.classify(path, kind), "security": scan}


DOWNLOAD_FIELDS = ("formats_offered", "kind", "path", "bytes", "sha256", "served_content_type", "downloaded_at")


def process(ch: CompaniesHouse, job: dict, previous: dict | None, raw_dir: Path, root: Path, max_bytes: int) -> dict:
    """Download only if missing; always re-run the local checks so improved checks apply to old files."""
    try:
        have_file = previous and previous.get("status") == "ok" and (root / previous["path"]).exists()
        dl = {k: previous[k] for k in DOWNLOAD_FIELDS} if have_file else download_one(ch, job, raw_dir, root, max_bytes)
        return {**job, "status": "ok", **dl, **describe(root / dl["path"], dl["kind"])}
    except Exception as e:  # record the failure and carry on with the other documents
        return {**job, "status": "error", "error": f"{type(e).__name__}: {e}"}


def run(ch: CompaniesHouse, recon: dict, previous: dict, raw_dir: Path, root: Path, max_bytes: int) -> dict:
    have = {d["transaction_id"]: d for d in previous.get("documents", []) if d.get("status") == "ok"}
    docs = []
    for rec in recon["groups"]:
        for job in jobs_for(rec):
            doc = process(ch, job, have.get(job["transaction_id"]), raw_dir, root, max_bytes)
            docs.append(doc)
            summary = (
                f"{doc['format']:<12} {doc.get('pages', '-')}p {doc['bytes'] / 1e6:.1f}MB"  # iXBRL has no pages
                if doc["status"] == "ok"
                else f"ERROR {doc['error']}"
            )
            log.info(
                "%-9s %-13s %-6s %s %s",
                doc["filer_company_number"],
                doc["source"],
                doc["role"],
                doc["made_up_date"],
                summary,
            )
    return {
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "api_calls_this_run": ch.api_calls,
        "documents": docs,
    }
