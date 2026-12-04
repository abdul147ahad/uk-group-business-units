"""Build DocumentText models from the manifest, the read step's page text and any Docling readings."""

from __future__ import annotations

from pathlib import Path

from ..domain.documents import DocumentText, PageText
from . import layout, pagetext


def document_text(manifest_doc: dict, text_dir: Path, layout_dir: Path | None = None) -> DocumentText:
    filer, path = manifest_doc["filer_company_number"], manifest_doc["path"]
    _, pages = pagetext.load(pagetext.text_path(text_dir, filer, path))
    second = layout.load(layout.layout_path(layout_dir, filer, path)) if layout_dir else {}
    return DocumentText(
        doc_sha256=manifest_doc["sha256"],
        filer_company_number=manifest_doc["filer_company_number"],
        source_path=manifest_doc["path"],
        made_up_date=manifest_doc["made_up_date"],
        role=manifest_doc["role"],
        pages={
            n: PageText(page=n, text=p["text"], method=p["method"], mean_conf=p.get("mean_conf"))
            for n, p in pages.items()
        },
        layout_pages={
            n: PageText(page=n, text=r["text"], method="layout", markdown=r["markdown"])
            for n, r in second.items()
            if r["trusted"]
        },
    )


def by_sha(manifest_docs: list[dict], text_dir: Path, layout_dir: Path | None = None):
    """A `load_document(doc_sha256)` function for the Resolver."""
    index = {d["sha256"]: d for d in manifest_docs if d.get("status") == "ok"}

    def load(doc_sha256: str) -> DocumentText | None:
        d = index.get(doc_sha256)
        return document_text(d, text_dir, layout_dir) if d else None

    return load
