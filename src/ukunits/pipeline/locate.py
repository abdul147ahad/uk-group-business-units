"""Step B: locate the key pages of every read document and plan their second reading.

Rules only, a few seconds for all filings. Output per document: ranked pages with reasons,
and the Docling plan (which pages, which trigger) that the layout step then carries out.
"""

from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from ..documents import pagetext
from ..locate.layout_plan import plan
from ..locate.locator import locate
from ..locate.search import search

log = logging.getLogger(__name__)


def run(
    manifest_docs: list[dict],
    text_dir: Path,
    *,
    max_layout_pages: int,
    low_conf_share: float,
    embed=None,
    classify=None,
    parallel: int = 1,
) -> dict:
    """`embed` (texts -> vectors): pages by meaning, checked by `classify` (a model); None = the rules locator."""

    def one(d: dict) -> dict | None:
        path = pagetext.text_path(text_dir, d["filer_company_number"], d["path"])
        if not path.exists():
            log.warning("no page text for %s; run the read step first", d["path"])
            return None
        _, pages = pagetext.load(path)
        texts = {n: p["text"] for n, p in pages.items()}
        located = search(d["sha256"], texts, embed, classify=classify) if embed else locate(d["sha256"], texts)
        jobs = plan(located, pages, max_pages=max_layout_pages, low_conf_share=low_conf_share)
        log.info("%s %s: key pages %s, Docling pages %s", d["role"], d["path"], located.selected_pages(),
                 [j.page for j in jobs])  # fmt: skip
        return {
            "group_id": d["group_id"],
            "role": d["role"],
            "path": d["path"],
            "filer_company_number": d["filer_company_number"],
            "pages_in_document": len(pages),
            **located.model_dump(),
            "layout_plan": [j.model_dump() for j in jobs],
        }

    docs = [d for d in manifest_docs if d.get("status") == "ok"]
    with ThreadPoolExecutor(max(1, parallel)) as pool:  # filings are independent; order kept
        out = [r for r in pool.map(one, docs) if r is not None]
    return {"documents": out}
