"""Phase 2: turn every downloaded document into page text.

Per page, the reader is chosen by what the page holds: its own text layer when it has
one, otherwise OCR. Pages are processed in parallel in chunks; each document is written
as one gzipped JSON-lines file (a header line, then one line per page) once all its
pages are done, so an interrupted run resumes at the first unfinished document.

Page line: {"page", "method", "text", "mean_conf", "seconds", "words"}, where words are
compact arrays [text, conf, left, top, width, height, block, par, line] (empty for text-layer pages).
"""

from __future__ import annotations

import gzip
import json
import logging
import time
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

import pypdfium2 as pdfium

from ..documents import ixbrl, ocr, package, pagetext, pdftext

log = logging.getLogger(__name__)

CHUNK_PAGES = 8


def read_chunk(path: str, pages: list[int], dpi: int) -> list[dict]:
    """Worker: read a run of pages from one PDF. Top-level so it can run in another process."""
    out = []
    pdf = pdfium.PdfDocument(path)
    try:
        for page in pages:
            start = time.perf_counter()
            text = pdftext.page_text(pdf, page)
            if pdftext.has_text_layer(text):
                out.append({"page": page, "method": "text_layer", "text": text, "mean_conf": None, "words": []})
            else:
                result = ocr.ocr_page(pdf, page, dpi)
                out.append(
                    {
                        "page": page,
                        "method": "ocr",
                        "text": result.text,
                        "mean_conf": result.mean_conf,
                        "words": [
                            [w.text, w.conf, w.left, w.top, w.width, w.height, w.block, w.par, w.line]
                            for w in result.words
                        ],
                    }
                )
            out[-1]["seconds"] = round(time.perf_counter() - start, 3)
    finally:
        pdf.close()
    return out


def read_xhtml(path: Path, raw: bytes | None = None) -> tuple[list[dict], list[dict]]:
    """iXBRL: exact text per (CSS-marked) page, plus tagged facts. No OCR, so it runs inline.
    `raw` = the report's bytes when it came out of a filing package (zip)."""
    start = time.perf_counter()
    doc = ixbrl.read_ixbrl(raw if raw is not None else path.read_bytes())
    seconds = round((time.perf_counter() - start) / max(len(doc.pages), 1), 3)
    pages = [
        {"page": i, "method": "ixbrl", "text": text, "mean_conf": None, "words": [], "seconds": seconds}
        for i, text in enumerate(doc.pages, start=1)
    ]
    facts = [vars(f) | {"dimensions": doc.contexts.get(f.context, {})} for f in doc.facts]
    return pages, facts


def output_path(text_dir: Path, doc: dict) -> Path:
    return pagetext.text_path(text_dir, doc["filer_company_number"], doc["path"])


def is_done(path: Path, sha256: str) -> bool:
    if not path.exists():
        return False
    with gzip.open(path, "rt") as fh:
        return json.loads(fh.readline()).get("sha256") == sha256


def write_document(path: Path, doc: dict, pages: list[dict], facts: list[dict] | None = None) -> dict:
    pages.sort(key=lambda p: p["page"])
    ocr_pages = [p for p in pages if p["method"] == "ocr"]
    header = {
        "sha256": doc["sha256"],
        "source_path": doc["path"],
        "pages": len(pages),
        "ocr_pages": len(ocr_pages),
        "cpu_seconds": round(sum(p["seconds"] for p in pages), 1),
        "mean_conf": round(sum(p["mean_conf"] for p in ocr_pages) / len(ocr_pages), 1) if ocr_pages else None,
        "ocr_engine": "tesseract" if ocr_pages else None,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".part")
    with gzip.open(tmp, "wt") as fh:
        fh.write(json.dumps({**header, "facts": facts or []}, ensure_ascii=False) + "\n")
        for p in pages:
            fh.write(json.dumps(p, ensure_ascii=False) + "\n")
    tmp.replace(path)
    return header


def run(documents: list[dict], root: Path, text_dir: Path, workers: int, dpi: int = ocr.DEFAULT_DPI) -> dict:
    todo: list[dict] = []
    summaries: list[dict] = []
    started = time.perf_counter()
    for doc in documents:
        if doc.get("status") != "ok":
            continue
        out = output_path(text_dir, doc)
        if is_done(out, doc["sha256"]):
            continue
        if doc["kind"] in ("xhtml", "zip"):
            raw = package.read_report(root / doc["path"]) if doc["kind"] == "zip" else None
            pages, facts = read_xhtml(root / doc["path"], raw)
            header = write_document(out, doc, pages, facts)
            summaries.append({"path": doc["path"], **header})
            log.info(
                "%-9s %-6s %s %4dp ixbrl, %d facts",
                doc["filer_company_number"],
                doc["role"],
                doc["made_up_date"],
                header["pages"],
                len(facts),
            )
            continue
        todo.append(doc)
    total_pages = sum(d["pages"] for d in todo)
    log.info("%d documents, %d pages to read with %d workers", len(todo), total_pages, workers)

    by_tx = {d["transaction_id"]: d for d in todo}
    collected: dict[str, list[dict]] = defaultdict(list)
    done_pages = 0
    with ProcessPoolExecutor(max_workers=workers) as pool:
        futures = {}
        for doc in todo:
            for i in range(1, doc["pages"] + 1, CHUNK_PAGES):
                pages = list(range(i, min(i + CHUNK_PAGES, doc["pages"] + 1)))
                futures[pool.submit(read_chunk, str(root / doc["path"]), pages, dpi)] = doc["transaction_id"]
        for fut in as_completed(futures):
            tx = futures[fut]
            collected[tx].extend(fut.result())
            done_pages += CHUNK_PAGES
            doc = by_tx[tx]
            if len(collected[tx]) == doc["pages"]:
                header = write_document(output_path(text_dir, doc), doc, collected.pop(tx))
                summaries.append({"path": doc["path"], **header})
                elapsed = time.perf_counter() - started
                log.info(
                    "%-9s %-6s %s %4dp conf %s  [%d/%d pages, %.0fs]",
                    doc["filer_company_number"],
                    doc["role"],
                    doc["made_up_date"],
                    header["pages"],
                    header["mean_conf"],
                    min(done_pages, total_pages),
                    total_pages,
                    elapsed,
                )
    return {
        "documents_read": len(summaries),
        "pages": sum(s["pages"] for s in summaries),
        "wall_seconds": round(time.perf_counter() - started, 1),
        "cpu_seconds": round(sum(s["cpu_seconds"] for s in summaries), 1),
        "workers": workers,
        "documents": summaries,
    }
