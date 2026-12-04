"""Second reading of a page by a vision language model : it reads the page image.

On 19 hard test pages it recovered every answer-key quote Tesseract missed (white text on dark,
narrow columns, grey shading) and kept every control quote. Vision models shrink large images
internally, so the page is sent as two overlapping horizontal bands at 200 dpi.

The reading must have the same shape as Docling's, because step C's finders read that shape:
headings marked '##', tables as markdown tables, and pictures (charts, diagrams) as '<!-- image -->'
rather than their labels (a pie chart's 'Transport - 31%' is not a business). The text the two
bands share is kept once (`join_bands`).

Guard against a model inventing or dropping text (see `trusted`): a reading much shorter than the
primary one dropped text; one much longer must be confirmed by a second reading of the page cut into
3 bands instead of 2. Real text reads the same however the page is cut; invented text does not
(the top half of Unilever p4, a photo, came back as a made-up 2019 balance sheet).
"""

from __future__ import annotations

import difflib
import io
import re
from collections import Counter
from pathlib import Path

import pypdfium2 as pdfium

from ..llm.client import OllamaClient

PROMPT = (
    "Transcribe this part of an annual report page as Markdown, exactly as written, in reading order. "
    "Read each column top to bottom before moving to the next.\n"
    "- Start each heading with '## '.\n"
    "- Write each table as a Markdown table: one table row per line, cells separated by '|', and a line "
    "like '|---|---|' under the header row. Keep every number in its row.\n"
    "- Text in coloured, shaded or dark boxes is ordinary text: transcribe it.\n"
    "- For a chart, graph, diagram, map or photograph, write the single line '<!-- image -->' instead of "
    "the words inside it.\n"
    "Output only the transcription."
)
DPI, BANDS, OVERLAP = 200, 2, 0.05
MAX_TOKENS = 4096  # per band; a dense page band is ~1,500 tokens, so a reading this long is a run-on
CONFIRM_BANDS = 3  # the second, differently cut reading of a long page
MIN_AGREEMENT = 0.8  # share of the reading's words the confirming reading must also contain


def bands(pdf_path: Path, page: int, n: int = BANDS) -> list[bytes]:
    pdf = pdfium.PdfDocument(str(pdf_path))
    try:
        image = pdf[page - 1].render(scale=DPI / 72).to_pil().convert("RGB")
    finally:
        pdf.close()
    out, step, pad = [], image.height / n, int(image.height * OVERLAP)
    for i in range(n):
        top, bottom = max(0, int(i * step) - pad), min(image.height, int((i + 1) * step) + pad)
        buf = io.BytesIO()
        image.crop((0, top, image.width, bottom)).save(buf, format="PNG")
        out.append(buf.getvalue())
    return out


_FENCE = re.compile(r"^\s*```\s*(?:markdown|md)?\s*$", re.I)


def _key(line: str) -> str:
    return re.sub(r"[\s|#*_\-:]+", " ", line).strip().lower()


def unfence(text: str) -> str:
    """The model sometimes wraps its answer in a ```markdown fence: drop the fence lines."""
    return "\n".join(x for x in text.splitlines() if not _FENCE.match(x)).strip("\n")


def join_bands(first: str, second: str, window: int = 40, max_gap: int = 5) -> str:
    """The two bands as one reading: the lines at the start of the second band that repeat the end of
    the first (the overlap strip, or a block both bands saw) are dropped. The model may skip a line
    in one band, so the repeat can come in pieces: follow them while the gap between pieces is small."""
    a, b = first.splitlines(), second.splitlines()
    tail = [k for x in a[-window:] if (k := _key(x))]
    head_idx = [i for i, x in enumerate(b[:window]) if _key(x)]  # non-blank lines of band 2
    head = [_key(b[i]) for i in head_idx]
    m = difflib.SequenceMatcher(None, tail, head, autojunk=False)
    cut, chars = 0, 0
    for blk in sorted(m.get_matching_blocks(), key=lambda x: x.b):
        if not blk.size:
            continue
        if blk.b - cut > max_gap:
            break
        cut, chars = blk.b + blk.size, chars + sum(len(x) for x in head[blk.b : blk.b + blk.size])
    if cut == 0 or chars < 20:  # nothing repeated (short lines like '2025' repeat by chance)
        return "\n".join(a + b)
    return "\n".join(a + b[head_idx[cut - 1] + 1 :])


class VLMReader:
    def __init__(self, client: OllamaClient):
        self.client = client
        self.name = f"vlm:{client.model}"

    def read(self, pdf_path: Path, page: int, n: int = BANDS) -> str:
        """The page as markdown, in the shape Docling returns."""
        parts = [unfence(self.client.vision_text(PROMPT, [b])) for b in bands(pdf_path, page, n)]
        out = parts[0]
        for p in parts[1:]:
            out = join_bands(out, p)
        return out

    def confirm(self, pdf_path: Path, page: int, text: str) -> float:
        """How much of `text` a second reading, with the page cut into 3 bands, also contains."""
        return agreement(text, self.read(pdf_path, page, CONFIRM_BANDS))


def _words(text: str) -> Counter:
    return Counter(w for w in re.findall(r"[a-z0-9][a-z0-9'’.,%£$]*", text.lower()) if len(w) >= 3)


def agreement(text: str, other: str) -> float:
    """Share of `text`'s words (with repeats) that `other` also has."""
    a, b = _words(text), _words(other)
    return sum((a & b).values()) / max(1, sum(a.values()))


def needs_confirmation(text: str, primary_text: str) -> bool:
    return len(text.strip()) > 2.0 * len(primary_text.strip())


def trusted(text: str, primary_text: str, confirmed: float | None = None) -> bool:
    """Not much shorter than the primary reading (dropped text). Much longer (text the primary reading
    missed, or invented text) only when a differently cut second reading agrees (`confirmed`)."""
    primary, n = len(primary_text.strip()), len(text.strip())
    if primary == 0:
        return True
    if n < 0.5 * primary:
        return False
    return not needs_confirmation(text, primary_text) or (confirmed or 0.0) >= MIN_AGREEMENT
