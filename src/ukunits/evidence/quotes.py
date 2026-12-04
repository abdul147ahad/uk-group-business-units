"""Find a quote inside page text, tolerating small OCR differences.

OCR makes small slips ("all" -> "alt", "longer" -> "tonger"), so an exact search would
reject real quotes. We compare after normalising (case, curly quotes, whitespace) and
score the best-matching stretch of the page from 0 to 1 (1 = identical). A quote that
was never on the page scores far lower, so a threshold such as 0.95 separates the two.

Search: exact substring first. Otherwise every 4-character piece of the quote that also
occurs on the page "votes" for where the quote would start; the most-voted starts are
scored with a small sliding window and the best wins. Voting from every occurrence (not
one alignment) matters: for "gigajoule" the page held both "gigojoule" (the OCR'd word)
and "megajoule", and a single alignment picked the wrong one.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from difflib import SequenceMatcher

DEFAULT_THRESHOLD = 0.95
GRAM = 4  # piece length used to vote for candidate starts
MAX_CANDIDATES = 40
_QUOTE_CHARS = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"', "–": "-", "—": "-"})


@dataclass(frozen=True)
class QuoteMatch:
    score: float  # 0..1
    start: int  # span in the ORIGINAL page text
    end: int

    def found(self, threshold: float = DEFAULT_THRESHOLD) -> bool:
        return self.score >= threshold


def normalise(text: str) -> tuple[str, list[int]]:
    """Lowercase, straighten quotes, collapse whitespace. Returns (text, index into original)."""
    out: list[str] = []
    index: list[int] = []
    for i, ch in enumerate(text.translate(_QUOTE_CHARS).lower()):
        if ch.isspace():
            if out and out[-1] == " ":
                continue
            ch = " "
        out.append(ch)
        index.append(i)
    return "".join(out), index


def _candidate_starts(q: str, t: str) -> list[int]:
    """Start positions in t, most-voted first, implied by shared GRAM-length pieces."""
    votes: Counter[int] = Counter()
    for i in range(max(1, len(q) - GRAM + 1)):
        piece = q[i : i + GRAM]
        j = t.find(piece)
        while j != -1:
            votes[max(0, j - i)] += 1
            j = t.find(piece, j + 1)
    return [pos for pos, _ in votes.most_common(MAX_CANDIDATES)] or [0]


def find_quote(quote: str, page_text: str, slack: int = 8) -> QuoteMatch:
    q, _ = normalise(quote)
    q = q.strip()
    t, index = normalise(page_text)
    if not q or not t:
        return QuoteMatch(0.0, 0, 0)

    def span(a: int, b: int) -> tuple[int, int]:
        return index[a], index[min(b, len(index)) - 1] + 1

    exact = t.find(q)
    if exact >= 0:
        return QuoteMatch(1.0, *span(exact, exact + len(q)))

    best = (0.0, 0)
    seen: set[int] = set()
    for s in _candidate_starts(q, t):
        for a in range(max(0, s - slack), min(len(t), s + slack + 1)):
            if a in seen:
                continue
            seen.add(a)
            r = SequenceMatcher(None, q, t[a : a + len(q)], autojunk=False).ratio()
            if r > best[0]:
                best = (r, a)
    score, a = best
    return QuoteMatch(round(score, 3), *span(a, a + len(q)))
