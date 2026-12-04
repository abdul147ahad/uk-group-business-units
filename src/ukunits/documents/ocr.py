"""OCR for image-only PDF pages with Tesseract.

Each page is rendered by pdfium to a grayscale image at a fixed DPI and piped to the
`tesseract` command (no temp files). We ask for TSV output: one row per word with its
position on the page and a confidence score 0-100. From that we keep
- the page text in Tesseract's reading order (blocks -> paragraphs -> lines), and
- every word with its box, so a quote can later be located on the page.

`OMP_THREAD_LIMIT=1` keeps each Tesseract process on one core; we parallelise across
pages instead, which scales better and makes per-page cost measurable.
"""

from __future__ import annotations

import csv
import io
import logging
import os
import subprocess
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

import pypdfium2 as pdfium

DEFAULT_DPI = 300
TESSERACT_TIMEOUT_S = 120
log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Word:
    text: str
    conf: float
    left: int
    top: int
    width: int
    height: int
    block: int
    par: int
    line: int


@dataclass
class PageText:
    page: int  # 1-based PDF page index
    text: str
    words: list[Word] = field(default_factory=list)
    mean_conf: float = 0.0
    seconds: float = 0.0
    dpi: int = DEFAULT_DPI

    def to_dict(self, with_words: bool = False) -> dict:
        d = asdict(self)
        if not with_words:
            d.pop("words")
        return d


def render_png(pdf: pdfium.PdfDocument, index: int, dpi: int = DEFAULT_DPI) -> bytes:
    """Render one page (0-based index) to grayscale PNG bytes."""
    page = pdf[index]
    try:
        image = page.render(scale=dpi / 72, grayscale=True).to_pil()
    finally:
        page.close()
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    return buf.getvalue()


def parse_tsv(tsv: str) -> list[Word]:
    """Tesseract TSV -> words (level 5 rows with real text)."""
    words = []
    for row in csv.DictReader(io.StringIO(tsv), delimiter="\t", quoting=csv.QUOTE_NONE):
        text = (row.get("text") or "").strip()
        if row.get("level") != "5" or not text:
            continue
        words.append(
            Word(
                text=text,
                conf=float(row["conf"]),
                left=int(row["left"]),
                top=int(row["top"]),
                width=int(row["width"]),
                height=int(row["height"]),
                block=int(row["block_num"]),
                par=int(row["par_num"]),
                line=int(row["line_num"]),
            )
        )
    return words


def words_to_text(words: list[Word]) -> str:
    """Rebuild text: words joined by spaces, lines by newlines, paragraphs by a blank line."""
    out: list[str] = []
    prev_par = prev_line = None
    for w in words:
        par, line = (w.block, w.par), (w.block, w.par, w.line)
        if prev_line is not None and line != prev_line:
            out.append("\n\n" if par != prev_par else "\n")
        elif out:
            out.append(" ")
        out.append(w.text)
        prev_par, prev_line = par, line
    return "".join(out)


def ocr_png(png: bytes, lang: str = "eng", psm: int = 3) -> list[Word]:
    """Run tesseract on PNG bytes. psm 3 = automatic page layout analysis."""
    result = subprocess.run(
        ["tesseract", "stdin", "stdout", "-l", lang, "--psm", str(psm), "tsv"],
        input=png,
        capture_output=True,
        timeout=TESSERACT_TIMEOUT_S,
        check=True,
        env={**os.environ, "OMP_THREAD_LIMIT": "1"},
    )
    return parse_tsv(result.stdout.decode("utf-8", errors="replace"))


def ocr_page(pdf: pdfium.PdfDocument, page: int, dpi: int = DEFAULT_DPI) -> PageText:
    """OCR one page (1-based) and time it."""
    start = time.perf_counter()
    png = render_png(pdf, page - 1, dpi)
    try:
        words = ocr_png(png)
    except subprocess.TimeoutExpired:  # a pathological page (e.g. dense artwork) must not stop the run
        try:
            words = ocr_png(png, psm=6)  # one uniform block: no layout analysis, usually much faster
            log.warning("page %d: layout analysis timed out; read as one block (psm 6)", page)
        except subprocess.TimeoutExpired:
            log.warning("page %d: OCR timed out twice; page left empty", page)
            words = []
    confs = [w.conf for w in words if w.conf >= 0]
    return PageText(
        page=page,
        text=words_to_text(words),
        words=words,
        mean_conf=round(sum(confs) / len(confs), 1) if confs else 0.0,
        seconds=round(time.perf_counter() - start, 2),
        dpi=dpi,
    )


def ocr_pages(path: Path, pages: list[int], dpi: int = DEFAULT_DPI) -> list[PageText]:
    pdf = pdfium.PdfDocument(str(path))
    try:
        return [ocr_page(pdf, p, dpi) for p in pages]
    finally:
        pdf.close()
