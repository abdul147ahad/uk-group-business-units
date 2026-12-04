"""Carry out the second-reading plans from the locate step: Docling (the `layout` Docker image) or a
vision language model through the host's Ollama (engine "vlm").

Writes data/layout/<filer>/<document stem>.jsonl.gz: a header line, then one record per page
with the reading's text and markdown, the triggers that chose it, and whether it is trusted.
Pages already done are skipped, so an interrupted run resumes where it stopped.

`escalate` then lets the vision model re-read the few pages Docling's reading may not be enough
for: Docling's reading failed its trust checks, or Tesseract was unsure of many of the page's words
(text on coloured or dark backgrounds, which Docling cannot see either: it uses Tesseract inside).
A trusted VLM reading replaces Docling's record, which is kept inside it under "docling".
"""

from __future__ import annotations

import gzip
import json
import logging
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from ..documents import pagetext
from ..documents.layout import MIN_COVERAGE, DoclingReader, coverage, layout_path, load, markdown_to_text, trusted
from ..documents.vlm import needs_confirmation
from ..documents.vlm import trusted as vlm_trusted
from ..llm.client import LLMError
from ..locate.signals import low_confidence_share

log = logging.getLogger(__name__)
ENGINE = "docling"

_reader: DoclingReader | None = None


def _init(threads: int) -> None:
    global _reader
    _reader = DoclingReader(threads)


def _read(task: tuple[str, int]) -> tuple[str, float]:
    pdf_path, page = task
    t0 = time.perf_counter()
    md = _reader.read(Path(pdf_path), page)
    return md, round(time.perf_counter() - t0, 2)


def run(
    located_docs: list[dict],
    root: Path,
    text_dir: Path,
    layout_dir: Path,
    *,
    workers: int,
    threads: int,
    min_text_share: float,
    engine: str = "docling",
    vlm_reader=None,
) -> dict:
    jobs, done_before = [], 0
    for d in located_docs:
        out = layout_path(layout_dir, d["filer_company_number"], d["path"])
        done = load(out)
        done_before += sum(j["page"] in done for j in d["layout_plan"])
        jobs += [(d, j) for j in d["layout_plan"] if j["page"] not in done]
    log.info("%d pages to read with %s (%d already done)", len(jobs), engine, done_before)
    t0 = time.perf_counter()
    results = []
    if jobs and engine == "vlm":  # one GPU model: pages in turn
        for d, j in jobs:
            s = time.perf_counter()
            try:
                md = vlm_reader.read(root / d["path"], j["page"])
            except LLMError as e:  # a run-on or failed reading: kept empty, so it is not trusted
                log.warning("page %s of %s not read: %s", j["page"], d["path"], e)
                md = ""
            results.append((md, round(time.perf_counter() - s, 2)))
    elif jobs:
        with ProcessPoolExecutor(max_workers=workers, initializer=_init, initargs=(threads,)) as pool:
            results = list(pool.map(_read, [(str(root / d["path"]), j["page"]) for d, j in jobs]))

    new: dict[str, list] = {}
    for (d, j), (md, secs) in zip(jobs, results, strict=True):
        new.setdefault(d["path"], []).append((j, md, secs))
    untrusted = 0
    for d in located_docs:  # every document with readings: add new pages, then re-derive text from markdown
        out = layout_path(layout_dir, d["filer_company_number"], d["path"])
        records = load(out)
        for j, md, secs in new.get(d["path"], []):
            records[j["page"]] = {
                "page": j["page"],
                "engine": engine,
                "triggers": j["triggers"],
                "markdown": md,
                "seconds": secs,
            }
        if not records:
            continue
        _, primary = pagetext.load(pagetext.text_path(text_dir, d["filer_company_number"], d["path"]))
        for n, r in records.items():  # cheap, so a change to markdown_to_text needs no new reading
            _judge(r, primary[n], root / d["path"], vlm_reader, min_text_share)
            untrusted += not r["trusted"]
        _write(out, d, engine, records)
    return {
        "pages_read": len(jobs),
        "already_done": done_before,
        "untrusted": untrusted,
        "wall_seconds": round(time.perf_counter() - t0, 1),
    }


def _judge(r: dict, primary: dict, pdf_path: Path, vlm_reader, min_text_share: float) -> None:
    """Text from the record's markdown, then whether to trust it, by the rules of the engine that read it."""
    r["text"] = markdown_to_text(r["markdown"])
    r["coverage"] = coverage(primary.get("words") or [], r["text"])
    vlm = r.get("engine") == "vlm"
    if vlm and "confirmed" not in r and needs_confirmation(r["text"], primary["text"]):
        try:  # much longer than the primary reading: does a differently cut reading agree?
            r["confirmed"] = round(vlm_reader.confirm(pdf_path, r["page"], r["text"]), 3) if vlm_reader else 0.0
        except LLMError as e:
            log.warning("page %s of %s not confirmed: %s", r["page"], pdf_path, e)
            r["confirmed"] = 0.0
    r["trusted"] = (vlm_trusted(r["text"], primary["text"], r.get("confirmed")) if vlm
                    else trusted(r["text"], primary["text"], min_text_share)) and (
        r["coverage"] is None or r["coverage"] >= MIN_COVERAGE)  # fmt: skip
    r["chars"], r["primary_chars"] = len(r["text"]), len(primary["text"])


def _write(out: Path, d: dict, engine: str, records: dict[int, dict]) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".tmp")
    with gzip.open(tmp, "wt") as fh:
        fh.write(json.dumps({"doc_sha256": d["doc_sha256"], "path": d["path"], "engine": engine}) + "\n")
        for n in sorted(records):
            fh.write(json.dumps(records[n]) + "\n")
    tmp.replace(out)


def escalation_reasons(record: dict | None, primary: dict, low_conf_share: float) -> list[str]:
    """Why the vision model should re-read a page Docling read; empty: Docling's reading is enough."""
    why = []
    if record is None or not record.get("trusted"):
        why.append("docling_untrusted")
    if low_confidence_share(primary.get("words") or []) >= low_conf_share:
        why.append("ocr_unsure")
    return why


def escalate(
    located_docs: list[dict],
    root: Path,
    text_dir: Path,
    layout_dir: Path,
    *,
    low_conf_share: float,
    min_text_share: float,
    vlm_reader=None,
) -> dict:
    """Re-read with the vision model the planned pages `escalation_reasons` picks. Without a reader, only
    counts them. A page is tried once: a VLM reading that is not trusted is noted on Docling's record."""
    picked = replaced = rejected = 0
    t0 = time.perf_counter()
    for d in located_docs:
        out = layout_path(layout_dir, d["filer_company_number"], d["path"])
        records = load(out)
        _, primary = pagetext.load(pagetext.text_path(text_dir, d["filer_company_number"], d["path"]))
        changed = False
        for j in d["layout_plan"]:
            n, r = j["page"], records.get(j["page"])
            if r is not None and (r.get("engine") == "vlm" or "escalation" in r):
                continue  # read by the VLM already, or tried before
            why = escalation_reasons(r, primary[n], low_conf_share)
            if not why:
                continue
            picked += 1
            if vlm_reader is None:
                continue
            s = time.perf_counter()
            try:
                md = vlm_reader.read(root / d["path"], n)
            except LLMError as e:
                log.warning("page %s of %s not read: %s", n, d["path"], e)
                md = ""
            new = {"page": n, "engine": "vlm", "triggers": j["triggers"], "escalated": why, "markdown": md,
                   "seconds": round(time.perf_counter() - s, 2)}  # fmt: skip
            _judge(new, primary[n], root / d["path"], vlm_reader, min_text_share)
            if new["trusted"]:
                if r is not None:
                    new["docling"] = r
                records[n] = new
                replaced += 1
            elif r is not None:
                r["escalation"] = {"reasons": why, "vlm_trusted": False, "vlm_chars": new["chars"]}
                rejected += 1
            changed = True
            log.info("p%s %s: %s (%s)", n, d["path"], "replaced" if new["trusted"] else "kept Docling", ",".join(why))
        if changed:  # the header keeps the engine that read the document (its pages say who read them)
            _write(out, d, ENGINE, records)
    return {"picked": picked, "replaced": replaced, "rejected": rejected,
            "wall_seconds": round(time.perf_counter() - t0, 1)}  # fmt: skip
