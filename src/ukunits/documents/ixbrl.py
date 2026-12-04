"""Read an iXBRL (inline XBRL) document: visible text split into pages, plus tagged facts.

Parsed with the standard library's HTMLParser on purpose: it never fetches anything
from the network and never expands XML entities, so a hostile file cannot make us
download content or blow up memory. Scripts, styles, the hidden `ix:header` and
`display:none` elements are not part of the visible text.

Pages: iXBRL has no real pages. Filing software marks printed pages with CSS
(`page-break-before/after`) or with page container classes (e.g. `portraitpage`). We
start a new page at each such mark. With no marks (e.g. an ESEF package), the text is cut into
sections of about 4,000 characters at paragraph boundaries and those are numbered as pages;
`page_marks_found=False` records that a "page" there is a section, not a printed page.

Facts: every `ix:nonNumeric` / `ix:nonFraction` with its concept name and context.
Contexts keep their dimension members, so segment facts (an axis such as
`ifrs-full:SegmentsAxis` with one member per segment) can be read directly.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from html.parser import HTMLParser

BLOCK_TAGS = {"p", "div", "br", "tr", "li", "h1", "h2", "h3", "h4", "h5", "h6", "table", "section"}
CELL_TAGS = {"td", "th"}
SKIP_TAGS = {"script", "style", "head", "title", "ix:header"}
VOID_TAGS = {"br", "img", "hr", "meta", "link", "input"}
PAGE_CLASS = re.compile(r"(^|\s)\w*page\w*(\s|$)", re.I)
BREAK_BEFORE = re.compile(r"(page-break-before|break-before)\s*:\s*(always|page)", re.I)
BREAK_AFTER = re.compile(r"(page-break-after|break-after)\s*:\s*(always|page)", re.I)
HIDDEN = re.compile(r"display\s*:\s*none", re.I)


@dataclass
class Fact:
    name: str
    context: str
    value: str
    kind: str  # nonNumeric | nonFraction
    page: int


@dataclass
class IxbrlDocument:
    pages: list[str]
    facts: list[Fact] = field(default_factory=list)
    contexts: dict[str, dict[str, str]] = field(default_factory=dict)  # id -> {dimension: member}
    page_marks_found: bool = False

    def segment_members(self, axis_hint: str = "segment") -> dict[str, set[str]]:
        """Dimension members on any axis whose name contains `axis_hint`, e.g. SegmentsAxis."""
        found: dict[str, set[str]] = {}
        for dims in self.contexts.values():
            for dim, member in dims.items():
                if axis_hint in dim.lower():
                    found.setdefault(dim, set()).add(member)
        return found


class _Reader(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.pages: list[list[str]] = [[]]
        self.stack: list[tuple[str, bool, bool]] = []  # (tag, hidden_or_skipped, breaks_after)
        self.skip_depth = 0
        self.page_marks = False
        self.facts: list[Fact] = []
        self.fact_stack: list[dict] = []
        self.contexts: dict[str, dict[str, str]] = {}
        self.context_id: str | None = None
        self.member_dim: str | None = None
        self.member_text: list[str] = []

    def _emit(self, text: str) -> None:
        if self.skip_depth == 0:
            self.pages[-1].append(text)
        for f in self.fact_stack:
            f["text"].append(text)

    def _new_page(self) -> None:
        self.page_marks = True
        if "".join(self.pages[-1]).strip():
            self.pages.append([])

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = {k: v or "" for k, v in attrs}
        style, cls = a.get("style", ""), a.get("class", "")

        if tag == "xbrli:context":
            self.context_id = a.get("id")
            self.contexts.setdefault(self.context_id or "", {})
        elif tag == "xbrldi:explicitmember":
            self.member_dim, self.member_text = a.get("dimension", ""), []
        elif tag in ("ix:nonnumeric", "ix:nonfraction"):
            self.fact_stack.append(
                {
                    "name": a.get("name", ""),
                    "context": a.get("contextref", ""),
                    "kind": "nonNumeric" if tag == "ix:nonnumeric" else "nonFraction",
                    "text": [],
                    "page": len(self.pages),
                }
            )

        if tag in VOID_TAGS:
            if tag == "br":
                self._emit("\n")
            return
        if BREAK_BEFORE.search(style) or (tag == "div" and PAGE_CLASS.search(cls)):
            self._new_page()
        skip = tag in SKIP_TAGS or bool(HIDDEN.search(style))
        if skip:
            self.skip_depth += 1
        self.stack.append((tag, skip, bool(BREAK_AFTER.search(style))))
        if tag in BLOCK_TAGS:
            self._emit("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag == "xbrldi:explicitmember" and self.context_id is not None and self.member_dim:
            self.contexts[self.context_id][self.member_dim] = "".join(self.member_text).strip()
            self.member_dim = None
        elif tag == "xbrli:context":
            self.context_id = None
        elif tag in ("ix:nonnumeric", "ix:nonfraction") and self.fact_stack:
            f = self.fact_stack.pop()
            value = re.sub(r"\s+", " ", "".join(f.pop("text"))).strip()
            self.facts.append(Fact(value=value, **f))

        # Close back to the matching open tag (tolerates unclosed children).
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                for _, skipped, breaks_after in reversed(self.stack[i:]):
                    if skipped:
                        self.skip_depth -= 1
                    if breaks_after:
                        self._new_page()
                del self.stack[i:]
                break
        if tag in BLOCK_TAGS:
            self._emit("\n")
        elif tag in CELL_TAGS:
            self._emit(" ")  # cells on one line, space separated, like OCR rows

    def handle_data(self, data: str) -> None:
        if self.member_dim is not None:
            self.member_text.append(data)
        self._emit(re.sub(r"\s+", " ", data))  # source line breaks are layout, not text


def _tidy(text: str) -> str:
    lines = [re.sub(r"[ \t\xa0]+", " ", ln).strip() for ln in text.splitlines()]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


SECTION_CHARS = 4000  # with no page marks, the report is cut into sections of about this size


def sections(text: str, size: int = SECTION_CHARS) -> list[str]:
    """Cut a long unpaged text at paragraph (else line) boundaries into pieces of about `size` characters,
    so a report filed without page marks still has page-sized units to search, read and cite."""
    out, cur = [], ""
    for para in re.split(r"\n\s*\n", text):
        pieces = [para] if len(para) <= size else para.split("\n")
        for piece in pieces:
            if cur and len(cur) + len(piece) + 2 > size:
                out.append(cur)
                cur = ""
            cur = f"{cur}\n\n{piece}" if cur else piece
    if cur:
        out.append(cur)
    return out or [""]


def read_ixbrl(raw: bytes) -> IxbrlDocument:
    reader = _Reader()
    reader.feed(raw.decode("utf-8", errors="replace"))
    reader.close()
    pages = [_tidy("".join(p)) for p in reader.pages]
    if not reader.page_marks and sum(map(len, pages)) > 2 * SECTION_CHARS:
        pages = sections("\n\n".join(pages))  # "pages" are sections here; page_marks_found=False says so
    return IxbrlDocument(
        pages=[p for p in pages if p] or [""],
        facts=reader.facts,
        contexts=reader.contexts,
        page_marks_found=reader.page_marks,
    )
