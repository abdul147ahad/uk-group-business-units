"""A page's text as sentences, each able to cite itself by line number.

OCR lines break mid-sentence, so a page's lines are joined first; each sentence keeps its span
in that joined text and the lines' spans, which turns it back into a line-range Citation.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass

from ..domain.documents import DocumentText
from ..domain.evidence import MAX_LINES, MAX_QUOTE_CHARS, Citation
from ..locate.signals import is_contents_page
from .lines import PageLines

_SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[A-Z(“\"'])")


@dataclass(frozen=True)
class Sentence:
    doc_sha256: str
    page: int
    text: str
    spans: tuple[tuple[int, int], ...]  # each line's span in the page's joined text
    start: int  # this sentence's span in the page's joined text
    end: int
    source: str = "primary"  # the reading it comes from: primary (Tesseract) or layout (second reading)

    @property
    def words(self) -> int:
        return len(self.text.split())

    @property
    def figures_share(self) -> float:
        """Share of words containing a digit: high for a table row read as a sentence."""
        ws = self.text.split()
        return sum(any(ch.isdigit() for ch in w) for w in ws) / max(len(ws), 1)

    def citation(self, around: re.Match | None = None) -> Citation:
        """The sentence's lines; if that is too long to quote, the lines around `around`."""
        first, last = PageLines.line_range(list(self.spans), self.start, self.end)
        if around is not None and (last - first + 1 > MAX_LINES or self.end - self.start > MAX_QUOTE_CHARS):
            a, b = self.start + around.start(), self.start + around.end()
            first, last = PageLines.line_range(list(self.spans), a, b)
            first, last = max(1, first - 1), last + 1
            last = min(last, first + MAX_LINES - 1, len(self.spans))
        return Citation(doc_sha256=self.doc_sha256, page=self.page, first_line=first,
                        last_line=min(last, first + MAX_LINES - 1), source=self.source)  # fmt: skip


def _figure_line(text: str) -> bool:
    """A table row: two or more words with digits, and they are at least half the line ('Turnover 2,106 10,315')."""
    ws = text.split()
    n = sum(any(ch.isdigit() for ch in w) for w in ws)
    return n >= 2 and n * 2 >= len(ws)


def _heading_line(text: str) -> bool:
    """In a second reading each paragraph is one line, so a short line with no closing punctuation is a heading
    ('2. Segment information', 'Segmental reporting'). Not used on Tesseract's text, whose lines break mid-sentence."""
    return len(text.split()) <= 8 and not re.search(r"[.!?:;,]$", text)


def sentences(
    doc: DocumentText,
    pages: Iterable[int] | None = None,
    *,
    second_reading: bool = False,
    table_breaks: bool = False,
) -> list[Sentence]:
    """Every sentence of the given pages (all by default), in page order.
    Tables of contents are skipped: they name every section and explain nothing.

    second_reading: on pages with a trusted second reading, take the sentences from it. Tesseract runs
    side-by-side columns into one line ('... Smiths Detection and certain Flex-Tek Operating profit is stated
    after ...'); a layout reading keeps them apart.
    table_breaks: a table row ends a sentence, so a sentence never starts with the figures above it
    ('Non-current assets 3,567 18,205 ... (a) The 2024 and 2023 comparatives have been restated ...'); in a
    second reading, so does a heading ('2. Segment information Segmental reporting Following the demerger ...')."""
    out = []
    for n in sorted(doc.pages if pages is None else set(pages) & set(doc.pages)):
        layout = second_reading and n in doc.layout_pages
        page = doc.layout_pages[n] if layout else doc.pages[n]
        if is_contents_page(page.text):
            continue
        lines = PageLines(page.text)
        text, spans = lines.joined()
        if not spans:
            continue
        cuts = sorted({x for ln, sp in zip(lines.lines, spans, strict=True)
                       if _figure_line(ln.text) or (layout and _heading_line(ln.text)) for x in sp}
                      if table_breaks else set())  # fmt: skip
        pos = 0
        for m in [*_SENTENCE_END.finditer(text), None]:
            end = m.start() if m else len(text)
            for a, b in _pieces(text, pos, end, cuts):
                out.append(
                    Sentence(doc.doc_sha256, n, text[a:b], tuple(spans), a, b, "layout" if layout else "primary")
                )
            pos = m.end() if m else len(text)
    return out


def _pieces(text: str, start: int, end: int, cuts: list[int]) -> list[tuple[int, int]]:
    """[start, end) split at the cut points inside it, each piece without its outer spaces; empty pieces dropped."""
    bounds = [start, *(c for c in cuts if start < c < end), end]
    out = []
    for a, b in zip(bounds, bounds[1:], strict=False):
        while a < b and text[a] == " ":
            a += 1
        while b > a and text[b - 1] == " ":
            b -= 1
        if b > a:
            out.append((a, b))
    return out
