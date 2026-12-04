"""Finders: each looks for one way filings name their parts, and returns candidates.

A candidate is a name plus the exact lines it came from (page, reading, line range), so
every unit the policy later keeps already has its citation. Finders never decide what is
a unit; they only report what the page says. The policy (extractor.py) decides.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from ...documents.layout import markdown_to_text
from ...evidence.lines import PageLines
from ...names import norm  # noqa: F401  (re-exported for finders' users)
from . import vocab


@dataclass(frozen=True)
class Candidate:
    name: str
    finder: str  # list | definition | table | heading | count | single
    page: int
    source: str  # primary | layout
    first_line: int
    last_line: int
    role: str  # segment_note | business_description
    count: int | None = None  # a stated number of parts (list and count finders)
    parts: str = ""  # what the filing calls its parts ("reportable segments", "product areas")
    detail: str = ""  # the text that follows the name (definitions), for descriptions and checks
    sep: str = ""  # definitions: how the name is joined to its text (colon, dash, is, comprises, ...)


@dataclass
class PageView:
    """One reading of one page: numbered lines, plus the Docling markdown where there is one."""

    page: int
    source: str
    role: str
    lines: PageLines
    markdown: str = ""
    md_line_to_text_line: dict[int, int] = field(default_factory=dict)

    @classmethod
    def build(cls, page: int, source: str, role: str, text: str, markdown: str = "") -> PageView:
        view = cls(page, source, role, PageLines(text), markdown)
        n = 0
        for i, md in enumerate(markdown.splitlines()):  # same rules as markdown_to_text, line by line
            if markdown_to_text(md):
                n += 1
                view.md_line_to_text_line[i] = n
        return view


def clean(name: str) -> str:
    """Strip list bullets, OCR specks, quotes and a trailing bracketed note from a name."""
    s = name.replace("&amp;", "&").strip()
    s = re.sub(r"^(?:www\.\S+\s+)+", "", s)  # a web address run into the next name
    s = re.sub(r"^(?:[-—–~•«»¢·*_|.,:;'\"‘’“”]+\s*|e\s+(?=[A-Z]))+", "", s)
    s = re.sub(r"\s*\((?:[^()]*)\)\s*$", "", s)  # "Building ... (construction contracts)"
    s = re.sub(r"[\s,.;:'\"‘’“”*_]+$", "", s)
    s = re.sub(r"\s+(?:£|€|\$|&|e|t|f)?\s?(?:m|bn|000s|million|billion)$", "", s, flags=re.I)  # "£m" headers
    return re.sub(r"\s+", " ", s).strip()


def _number(word: str | None) -> int | None:
    if not word:
        return None
    return int(word) if word.isdigit() else vocab.NUMBER_WORDS.get(word.lower())


def _joined(view: PageView) -> tuple[str, list[tuple[int, int]]]:
    return view.lines.joined()


_lines_of = PageLines.line_range


def _split_list(text: str, count: int | None) -> list[str]:
    """'A, B, C and D' -> [A, B, C, D]. Names may contain 'and' (Chemicals and Products), so only
    the last element is split at ' and ', and only when that fits a stated count. Semicolons alone
    separate items when that fits the count: 'A; B and C; and D, E and F' (Bupa's 'Bupa Global, India and UK')."""
    by_semicolon = [re.sub(r"^and\s+", "", i.strip(), flags=re.I) for i in text.split(";") if i.strip()]
    if count and len(by_semicolon) == count > 1:
        return [clean(i) for i in by_semicolon if clean(i)]
    items = [i.strip() for i in re.split(r"\s*[,;]\s*", text) if i.strip()]
    if items and re.match(r"and\s+", items[-1], re.I):
        items[-1] = re.sub(r"^and\s+", "", items[-1], flags=re.I)
    elif items and re.search(r"\s+and\s+", items[-1]):
        head, tail = re.split(r"\s+and\s+", items[-1], maxsplit=1)
        split = [*items[:-1], head, tail]
        if count is None or len(split) == count or len(items) != count:
            items = split
    return [clean(i) for i in items if clean(i)]


def lists(view: PageView) -> list[Candidate]:
    """'bp has three reportable segments: A, B, and C.' and 'two Engines for growth (A and B)'."""
    text, spans = _joined(view)
    out = []
    for m in vocab.LIST_INTRO.finditer(text):
        count = _number(m.group("count2")) or _number(m.group("count"))
        if m.group("comma") or m.group("of"):  # 'five Business Groups of A, B and C': after a count only
            if not count:
                continue
            stop = re.search(r",\s+(?=[a-z])|\.", text[m.end() : m.end() + 300])
            end = m.end() + stop.start() if stop else -1
        else:
            close = ")" if m.group("open") == "(" else "."
            end = text.find(close, m.end())
            stop = re.search(r"\.\s+[A-Z]", text[m.end() : end if end > 0 else len(text)])
            end = m.end() + stop.start() if stop else end
        if end <= m.end() or end - m.end() > 400:
            continue
        body = text[m.end() : end]
        if m.group("open") != "(":
            body = re.sub(r"\s*\([^()]*\)", "", body)  # 'Foods (previously reported as Nutrition)'
        if re.search(r"(?:^|\s)[-—–•~]\s", body):
            continue  # a bulleted list: each bullet is a definition line, read by `definitions`
        items = _split_list(body, count)
        if len(items) < 1 or any(len(i.split()) > 7 for i in items):
            continue  # not a list of names
        first, last = _lines_of(spans, m.start(), end)
        for item in items:
            out.append(
                Candidate(
                    item,
                    "list",
                    view.page,
                    view.source,
                    first,
                    last,
                    view.role,
                    count=count,
                    parts=m.group("parts").lower(),
                )
            )
    return out


_PROVIDES = re.compile(r"\b(?:we\s+provide|we\s+offer|providing|provides|offering)\s*:?\s+", re.I)


def provides(view: PageView) -> list[Candidate]:
    """What the group says it provides: 'providing health insurance, health provision and aged care
    services'. Lower-confidence than a list of parts; the policy uses it only as corroboration."""
    text, spans = _joined(view)
    out = []
    for m in _PROVIDES.finditer(text):
        end = text.find(".", m.end())
        end = end if 0 < end - m.end() <= 200 else -1
        if end < 0:
            continue
        body = re.sub(r"^a\s+(?:wide\s+)?(?:range|variety|portfolio)\s+of\s+", "", text[m.end() : end], flags=re.I)
        body = re.sub(r"\s+(?:to|for)\s+(?:our\s+)?(?:customers|clients)\b.*$", "", body, flags=re.I)
        body = re.sub(
            r"\s+(?:products?|services?|solutions?)(?:\s+and\s+(?:products?|services?|solutions?))?$",
            "",
            body,
            flags=re.I,
        )  # '... and aged care products and services'
        items = _split_list(body, None)
        if not 2 <= len(items) <= 8 or any(len(i.split()) > 5 for i in items):
            continue
        if len(items) == 2 and all(len(i.split()) == 1 for i in items):
            continue  # 'health and care services': one phrase describing a range, not two named parts
        first, last = _lines_of(spans, m.start(), end)
        out += [Candidate(i, "provides", view.page, view.source, first, last, view.role) for i in items]
    return out


def counts(view: PageView) -> list[Candidate]:
    """A stated number of parts without a list: 'five key market sectors'."""
    text, spans = _joined(view)
    out = []
    for m in vocab.COUNT_STATEMENT.finditer(text):
        n, parts = _number(m.group("count")), m.group("parts").lower()
        if n and n > 1 and not re.search(r"s$|businesses|units$", parts):
            continue  # '3 SEGMENT INFORMATION' is a note number, not a count
        first, last = _lines_of(spans, m.start(), m.end())
        out.append(
            Candidate(
                "",
                "count",
                view.page,
                view.source,
                first,
                last,
                view.role,
                count=_number(m.group("count")),
                parts=m.group("parts").lower(),
            )
        )
    return out


_DEFINITION = re.compile(
    r"^(?:[-—–~•«»¢·*]+\s*|e\s+(?=[A-Z]))*(?:[Tt]he\s+)?"
    r"(?P<name>[A-Za-z][\w&'’.\-]*(?:\s+(?:&|and|of|[A-Z][\w&'’.\-]*)){0,5}?)"
    r"(?P<sep>\s+[-—–]\s+|:\s|\s+segment\s+(?:includes|comprises|is)\b|\s+comprises\b|\s+includes\b|\s+consists\b"
    r"|\s+is\s+(?:a|an|the|our|recognised)\b|\s+operates\b|\s+helps\b|\s+development,)",
)
# With a colon or dash, a name may include lower-case words: 'Greene King pubs: Wet and food-led managed pubs'
_DEFINITION_LOOSE = re.compile(
    r"^(?:[-—–~•«»¢·*]+\s*|e\s+(?=[A-Z]))*(?P<name>[A-Z][\w&'’.\-]*(?:\s+[\w&'’.\-]+){0,4}?)(?P<sep>:\s|\s+[-—–]\s+)"
)
_ABBREVIATED = re.compile(r"\(\s*[\"“”']?(?P<name>[A-Z][A-Z&]{1,9})[\"“”']?\s*\)\s*(?P<sep>:\s)")
_ONLY_FIGURES = re.compile(r"^[\s\d.,%£$€¥()+\-–—~<>≥≤]*(?:m|bn|k|pts?|p\.a\.)?\s*$", re.I)
_SAME_STYLE = {"is": "is", "helps": "is", "operates": "is", "segment": "segment", "comprises": "comprises",
               "includes": "comprises", "consists": "comprises"}  # fmt: skip
_NOT_A_NAME = re.compile(
    r"^(?:it|we|this|our|they|there|which|revenue|revenues|note|notes|the group|group|company"
    r"|year|see|for|in|as|at|on|total|income|profit|costs?)$",
    re.I,
)


def definitions(view: PageView) -> list[Candidate]:
    """One line per part: '— Maritime comprises ...', 'Swire Coca-Cola: the manufacture ...'."""
    out = []
    ls = view.lines.lines
    for i, ln in enumerate(ls):
        m = _DEFINITION.match(ln.text)
        if not m and view.role == "segment_note":  # loose names only where a note defines its segments
            m = _DEFINITION_LOOSE.match(ln.text)
        abbr = _ABBREVIATED.search(ln.text)
        if abbr:  # the filing names the part by its abbreviation
            m = abbr
        if not m:
            continue
        name = clean(m.group("name"))
        if not name or _NOT_A_NAME.match(name) or vocab.GENERIC_LABEL.match(name) or vocab.NOT_A_PART.search(name):
            continue
        if _ONLY_FIGURES.match(ln.text[m.end("sep") :]):  # a chart legend, 'Transport - 31%': a share, not a definition
            continue
        sep = m.group("sep").strip().split()[0].lower().strip(":") or "colon"
        sep = {"-": "dash", "—": "dash", "–": "dash", "": "colon"}.get(sep, _SAME_STYLE.get(sep, sep))
        detail = ln.text[m.end("name") :].strip(" -—–:\"“”')")
        last = i
        while last + 1 < len(ls) and last - i < 2 and not _DEFINITION.match(ls[last + 1].text):
            last += 1  # the definition runs on for a line or two
            detail += " " + ls[last].text
        out.append(
            Candidate(
                name, "definition", view.page, view.source, ln.n, ls[last].n, view.role, detail=detail[:400], sep=sep
            )
        )
    return out


_NUM_CELL = re.compile(r"^[\s(\-–—$£€\"'‘’*]*[\d,]+(?:\.\d+)?\)?[%°*]?$|^[-–—_]$")
# Each figure is an atomic group: a run of digits, commas and spaces can then be split one way only, so a long
# line that is not a table row fails in linear time (the plain version backtracked exponentially, test run).
_ROW = re.compile(
    r"^(?P<label>[A-Za-z][A-Za-z&,'’.\- ]{1,70}?)[\s‘'\",.:_*]*\s(?P<nums>(?>\(?[\d,]+(?:\.\d+)?\)?[%°*]?"
    r"[\s,]*|[-–—_]\s*){2,})$"
)
ROW_MAX_CHARS = 300  # a table row is never longer


def _figures_below(md_lines: list[str], start: int) -> bool:
    """The table under a header row carries figures: at least half its value cells are numbers."""
    cells = []
    for md in md_lines[start:]:
        if not md.lstrip().startswith("|"):
            break
        cells += [c.strip(" *") for c in md.strip().strip("|").split("|")[1:] if c.strip(" *")]
    return bool(cells) and sum(bool(_NUM_CELL.match(c)) for c in cells) >= len(cells) / 2


def tables(view: PageView) -> list[Candidate]:
    """Labels of table rows that carry figures, and column headings of tables (Docling markdown)."""
    out = []
    for ln in view.lines.lines:  # primary text: 'Business & Industry 11,244 6,702 17,946'
        if view.source == "primary" and len(ln.text) <= ROW_MAX_CHARS and (m := _ROW.match(ln.text)):
            out.append(Candidate(clean(m.group("label")), "table", view.page, view.source, ln.n, ln.n, view.role))
    md_lines = view.markdown.splitlines()
    for i, md in enumerate(md_lines):
        if not md.lstrip().startswith("|") or i not in view.md_line_to_text_line:
            continue
        cells = [c.strip() for c in md.strip().strip("|").split("|")]
        n = view.md_line_to_text_line[i]
        header = i + 1 < len(md_lines) and re.match(r"^\s*\|?\s*:?-{3,}", md_lines[i + 1])
        if header and not _figures_below(md_lines, i + 2):
            continue  # a grid of text boxes (an infographic read as a table), not a table of figures
        if header:  # column headings: '| | Integrated Gas | Upstream | ... |'
            for c in cells[1:]:
                label = clean(re.sub(r"^.*\s-\s", "", c))  # 'Year ended 31 July 2025 - John Crane £m'
                if label and not _NUM_CELL.match(label):
                    out.append(Candidate(label, "table", view.page, view.source, n, n, view.role))
        elif cells and sum(bool(_NUM_CELL.match(c)) for c in cells[1:]) >= 2:
            out.append(Candidate(clean(cells[0]), "table", view.page, view.source, n, n, view.role))
    return [
        c
        for c in out
        if c.name
        and not vocab.GENERIC_LABEL.match(c.name)
        and not vocab.NOT_A_PART.search(c.name)
        and len(c.name.split()) <= 7
    ]


def headings(view: PageView) -> list[Candidate]:
    """Section headings: Docling's '## Greene King pubs', or a short line standing alone."""
    out = []
    md_lines = view.markdown.splitlines()
    for i, md in enumerate(md_lines):
        bold = re.fullmatch(r"\s*\*\*([^*]+)\*\*\s*", md)  # a line that is all bold is a sub-heading
        if (md.startswith("#") or bold) and i in view.md_line_to_text_line:
            name = clean(bold.group(1) if bold else md.lstrip("#"))
            n = view.md_line_to_text_line[i]
            if name and len(name.split()) <= 6:
                out.append(Candidate(name, "heading", view.page, view.source, n, n, view.role))
        header = i + 1 < len(md_lines) and re.match(r"^\s*\|?\s*:?-{3,}", md_lines[i + 1])
        if (
            md.lstrip().startswith("|")
            and header
            and i in view.md_line_to_text_line
            and not _figures_below(md_lines, i + 2)
        ):
            n = view.md_line_to_text_line[i]  # columns of text side by side, each under its heading
            for cell in md.strip().strip("|").split("|"):
                name = clean(cell.strip(" *"))
                if name and len(name.split()) <= 6:
                    out.append(Candidate(name, "heading", view.page, view.source, n, n, view.role))
    if view.source == "primary":
        for ln in view.lines.lines:
            words = ln.text.split()
            if (
                1 <= len(words) <= 5
                and not re.search(r"\d", ln.text)
                and ln.text[0].isalpha()
                and (ln.text.isupper() or ln.text.istitle() or ln.text[0].isupper() and len(words) <= 3)
            ):
                out.append(Candidate(clean(ln.text), "heading", view.page, view.source, ln.n, ln.n, view.role))
    return [c for c in out if c.name and not vocab.NOT_A_PART.search(c.name)]


def single_business(view: PageView) -> list[Candidate]:
    text, spans = _joined(view)
    out = []
    for m in vocab.SINGLE_BUSINESS.finditer(text):
        first, last = _lines_of(spans, m.start(), m.end())
        out.append(Candidate("", "single", view.page, view.source, first, last, view.role))
    return out


FINDERS = (lists, provides, counts, definitions, tables, headings, single_business)
