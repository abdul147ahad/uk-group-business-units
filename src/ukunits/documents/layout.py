"""Second reading of a scanned page with Docling: a layout model finds text blocks and their
reading order, then Tesseract reads each block.

Docling is optional (the `layout` dependency group, its own Docker image), so it is imported
only when a reader is built. Lessons built in:
  - give Docling the PDF page, not a rendered image (an image's pixels are taken as points);
  - cap OpenMP at the same thread count PyTorch uses, or torch's threads wait on each other.
"""

from __future__ import annotations

import gzip
import html
import json
import os
import re
from collections import Counter
from pathlib import Path


def layout_path(layout_dir: Path, filer: str, source_path: str) -> Path:
    """data/layout/<filer>/<same stem as the raw document>.jsonl.gz"""
    return layout_dir / filer / (Path(source_path).stem + ".jsonl.gz")


def load(path: Path) -> dict[int, dict]:
    """{page: record} of a layout file; empty when the document has none."""
    if not path.exists():
        return {}
    with gzip.open(path, "rt") as fh:
        fh.readline()  # header
        return {r["page"]: r for r in map(json.loads, fh)}


def markdown_to_text(md: str) -> str:
    """Plain text from a second reading's markdown (VLM or Docling): drop comments, table rules and markup."""
    md = re.sub(r"<!--.*?-->", " ", md, flags=re.S)
    md = re.sub(r"^\s*\|?\s*:?-{3,}.*$", " ", md, flags=re.M)
    # bold marks go without a trace: '**Swire Coca-Cola**: the ...' must read 'Swire Coca-Cola: the ...', not
    # 'Swire Coca-Cola  : the ...', which no definition rule matches (the vision model bolds names, Docling rarely)
    md = re.sub(r"\*\*|__", "", md)
    md = re.sub(r"[|#*_`]", " ", md)
    md = html.unescape(md)  # Docling writes '&' as '&amp;'
    return "\n".join(line.strip() for line in md.splitlines() if line.strip())


def trusted(layout_text: str, primary_text: str, min_share: float) -> bool:
    """Guard: Docling can return a blank page (whole page taken for a picture) or read a
    rotated page upside down; much less text than the primary reading means do not trust it."""
    primary = len(primary_text.strip())
    return primary == 0 or len(layout_text.strip()) >= min_share * primary


MIN_COVERAGE = 0.5  # a second reading must hold at least half the words Tesseract read with confidence
_MIN_WORDS = 30  # pages with fewer confident words (a cover, a photo) are not checked this way


def coverage(primary_words: list[list], text: str) -> float | None:
    """Share of the words Tesseract read with confidence (80+, 4+ letters) that the second reading also has.
    Docling read some rotated pages upside down ('MAIAJ2AD' for 'REVIEW') at a normal length, so a
    length check passed them; their coverage is near 0. A VLM reading that skipped a paragraph shows here
    too. None when the page has too few confident words to judge."""
    words = Counter(
        w for x in primary_words if x[1] >= 80 and len(w := x[0].strip(".,;:()'\"’‘“”").lower()) >= 4 and w.isalpha()
    )
    total = sum(words.values())
    if total < _MIN_WORDS:
        return None
    return sum((words & Counter(re.findall(r"[a-z]{4,}", text.lower()))).values()) / total


class DoclingReader:
    def __init__(self, threads: int):
        os.environ["OMP_THREAD_LIMIT"] = str(threads)
        from docling.datamodel.accelerator_options import AcceleratorDevice, AcceleratorOptions
        from docling.datamodel.base_models import InputFormat
        from docling.datamodel.pipeline_options import PdfPipelineOptions, TesseractCliOcrOptions
        from docling.document_converter import DocumentConverter, PdfFormatOption

        opts = PdfPipelineOptions(do_ocr=True, do_table_structure=True)
        opts.ocr_options = TesseractCliOcrOptions(lang=["eng"], force_full_page_ocr=True)
        opts.accelerator_options = AcceleratorOptions(num_threads=threads, device=AcceleratorDevice.CPU)
        self._converter = DocumentConverter(format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=opts)})

    def read(self, pdf_path: Path, page: int) -> str:
        """Markdown of one page (1-based), with headings (#) and tables (|) kept."""
        return self._converter.convert(pdf_path, page_range=(page, page)).document.export_to_markdown()
