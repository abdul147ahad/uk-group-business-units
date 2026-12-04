"""Facts about one page, each a pure function of its stored text or OCR words.

Words are the read step's OCR records: [text, confidence, left, top, width, height, block, par, line].
"""

from __future__ import annotations

import re
import statistics

LOW_CONFIDENCE = 60  # Tesseract word confidence (0-100) below which a word is likely misread
_PAGE_REF = re.compile(r"(?:^|\s)\d{1,3}(?:\s*[-–]\s*\d{1,3})?\s*$")


def lines(text: str) -> list[str]:
    return [line.strip() for line in text.splitlines() if line.strip()]


def is_contents_page(text: str) -> bool:
    """A table of contents names every section, so it must never be mistaken for one of them.

    Signs: a 'Contents' line near the top, or most short lines ending in a page number.
    """
    ls = lines(text)
    if not ls:
        return False
    if any(re.fullmatch(r"(table of )?contents", line, re.I) for line in ls[:6]):
        return True
    short = [line for line in ls if len(line) <= 80]
    numbered = sum(_contents_line(line) for line in short)
    return len(short) >= 12 and numbered / len(short) >= 0.5


_LEADING_NUMBER = re.compile(r"^(?:note\s*)?\d{1,2}[.)]?\s+", re.I)
_NUMBER_TOKEN = re.compile(r"^\(?\d[\d,.]*\)?%?$")


def _contents_line(line: str) -> bool:
    """Titles, each followed by its page number: 'Strategic report 2', '2 Segment information 136', or two
    columns, 'Mace at a glance 2 Group Executive Chair's review 92'. A row of figures has two numbers side by
    side ('Turkiye 442 307'): tables of figures were taken for contents pages and skipped (Rolls-Royce p140,
    'Segmental analysis continued'; BP's '2024 at a glance')."""
    if not _PAGE_REF.search(line):
        return False
    tokens = [t for t in _LEADING_NUMBER.sub("", line.strip()).split() if re.search(r"\w", t)]
    numbers = [bool(_NUMBER_TOKEN.match(t)) for t in tokens]
    return not all(numbers) and not any(a and b for a, b in zip(numbers, numbers[1:], strict=False))


def low_confidence_share(words: list[list]) -> float:
    """Share of words Tesseract read with confidence under LOW_CONFIDENCE (0 when no words)."""
    confs = [w[1] for w in words if w[0].strip()]
    return sum(c < LOW_CONFIDENCE for c in confs) / len(confs) if confs else 0.0


def text_columns(words: list[list]) -> int:
    """Number of side-by-side prose columns, found from vertical gutters no word crosses.

    A gutter only counts when the text on both sides reads like prose (lines of 4+ words),
    so a table's empty strips between figures are not mistaken for columns.
    """
    if not words:
        return 0
    left_edge = min(w[2] for w in words)
    right_edge = max(w[2] + w[4] for w in words)
    cover = [0] * (right_edge + 1)
    for w in words:
        for x in range(w[2], w[2] + w[4]):
            cover[x] += 1
    min_gap = max(12, right_edge // 100)
    gutters, run = [], None
    for x in range(left_edge, right_edge):
        if cover[x] == 0:
            run = x if run is None else run
        elif run is not None:
            if x - run >= min_gap:
                gutters.append((run + x) // 2)
            run = None

    def prose(ws: list[list]) -> bool:
        by_line: dict[tuple, int] = {}
        for w in ws:
            by_line[(w[6], w[7], w[8])] = by_line.get((w[6], w[7], w[8]), 0) + 1
        return bool(by_line) and statistics.median(by_line.values()) >= 4

    def splits_prose(g: int) -> bool:
        return prose([w for w in words if w[2] + w[4] <= g]) and prose([w for w in words if w[2] >= g])

    cuts = [g for g in gutters if splits_prose(g)]
    return len(cuts) + 1
