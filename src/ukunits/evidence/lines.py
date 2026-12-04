"""Number the lines of a page so evidence can be cited by reference instead of by copy.

Lines are the natural unit of OCR output (Tesseract reports words by line). Blank lines
are not numbered. Each Line keeps its exact character offsets in the page text, so a
line range maps back to one exact slice of that text.

References look like 'p136.L12' or 'p136.L12-L14' (also accepted: 'p136.L12-14').
"""

from __future__ import annotations

import re
from dataclasses import dataclass

REF = re.compile(r"^\s*p(\d+)\.L(\d+)(?:\s*-\s*L?(\d+))?\s*$", re.I)


@dataclass(frozen=True)
class Line:
    n: int  # 1-based, blank lines skipped
    start: int  # offsets into the page text
    end: int
    text: str


class PageLines:
    def __init__(self, text: str):
        self.text = text
        self.lines: list[Line] = []
        pos = 0
        for raw in text.split("\n"):
            stripped = raw.strip()
            if stripped:
                lead = len(raw) - len(raw.lstrip())
                start = pos + lead
                self.lines.append(Line(len(self.lines) + 1, start, start + len(stripped), stripped))
            pos += len(raw) + 1

    def __len__(self) -> int:
        return len(self.lines)

    def span(self, first: int, last: int) -> tuple[int, int]:
        """Character span covering lines first..last (inclusive). Raises IndexError if out of range."""
        if not (1 <= first <= last <= len(self.lines)):
            raise IndexError(f"lines {first}-{last} not on page (it has {len(self.lines)})")
        return self.lines[first - 1].start, self.lines[last - 1].end

    def lines_covering(self, start: int, end: int) -> tuple[int, int]:
        """Smallest line range containing the character span [start, end)."""
        hit = [ln.n for ln in self.lines if ln.start < end and ln.end > start]
        if not hit:
            raise IndexError("character span touches no line")
        return hit[0], hit[-1]

    def joined(self) -> tuple[str, list[tuple[int, int]]]:
        """The lines joined by single spaces (sentences run over lines), with each line's span in that string."""
        parts, spans, pos = [], [], 0
        for ln in self.lines:
            parts.append(ln.text)
            spans.append((pos, pos + len(ln.text)))
            pos += len(ln.text) + 1
        return " ".join(parts), spans

    @staticmethod
    def line_range(spans: list[tuple[int, int]], start: int, end: int) -> tuple[int, int]:
        """Line numbers (first, last) covering [start, end) of the joined string."""
        hit = [i + 1 for i, (a, b) in enumerate(spans) if a < end and b > start]
        return hit[0], hit[-1]

    def render(self, page: int) -> str:
        """Numbered view of the page, as an extractor or a reviewer sees it."""
        return "\n".join(f"p{page}.L{ln.n}: {ln.text}" for ln in self.lines)


def parse_ref(ref: str) -> tuple[int, int, int]:
    """'p136.L12-L14' -> (136, 12, 14). Raises ValueError on anything else."""
    m = REF.match(ref)
    if not m:
        raise ValueError(f"not a line reference: {ref!r}")
    page, first = int(m.group(1)), int(m.group(2))
    return page, first, int(m.group(3) or first)
