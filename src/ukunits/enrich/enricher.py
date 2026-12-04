"""Step E: answer the five dimensions for each unit with a sentence from the filing, or "not stated".

1. A unit's pages: where it is a heading (its review page), where it is named most, and the pages
   step C cited for it. Tables of contents and the report's back matter score nothing.
2. A sentence speaks for a unit when it names the unit, or sits on that unit's own review page
   without naming another unit. With one unit, the whole group speaks for it.
3. Offering: the unit's own definition from step C, else the best sentence by cue score (cues.py).
   The four other dimensions: chosen by a selector (selector.py) among the cued sentences, or by
   cue score when none is given. Answers are extractive: the citation, resolved later, is the text.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from ..domain.documents import DocumentText
from ..domain.evidence import Citation
from ..domain.units import BusinessUnit
from ..evidence.lines import PageLines
from ..evidence.sentences import Sentence, sentences
from ..extract.rules.vocab import PART_WORDS
from ..locate.signals import is_contents_page
from ..names import mention
from .cues import CUES, DIMENSIONS, MIN_SCORE, NOISE, PERFORMANCE
from .passages import PassageReader
from .selector import QUESTIONS, Checker, SentenceSelector

PAGES_PER_UNIT = 10  # 10 pages beat 6 on both development folds
HEADING_EXTRA_WORDS = 3  # 'CIVIL AEROSPACE UNDERLYING REVENUE' is still Civil Aerospace's heading
HARD = tuple(QUESTIONS)  # the four dimensions a selector answers
LLM_CANDIDATES = 50
EMBEDDER = None  # a function texts -> vectors (e.g. bge-m3); None = keyword cues rank the candidates
OWN_EVIDENCE_OFFERING = 2  # a unit's own evidence answers 'offering' when it says what is made or sold
_LIST_OF_PARTS = re.compile(r"\b" + PART_WORDS + r"\b", re.I)  # 'two Engines for growth (A and B)' names, not describes


@dataclass(frozen=True)
class Answer:
    dimension: str
    citation: Citation | None
    score: float
    sentence: str = ""
    method: str = "rules"  # or the model that chose it, e.g. 'ollama:qwen2.5:7b-instruct'


def unit_pages(
    doc: DocumentText, unit: BusinessUnit, others: list[str], overview: tuple[int, ...] = ()
) -> tuple[list[int], set[int]]:
    """(pages about the unit, best first; the subset where it is a heading).

    The strategic report describes units; the back half (notes, glossary, shareholder pages)
    names them in passing, so only its pages that step C cited (the segment note) are used.
    `overview` pages ("At a glance", found by step B) describe every unit in a line or two and
    are always included."""
    pattern = mention(unit.name)
    scored, headed = [], set()
    back_half = len(doc.pages) / 2
    for n, p in doc.pages.items():
        if n > back_half or is_contents_page(p.text):
            continue
        heading = has_heading(p.text, unit.name)
        named = min(len(pattern.findall(p.text)), 6)
        rivals = sum(min(len(mention(o).findall(p.text)), 3) for o in others)
        score = 6 * heading + named - 0.3 * rivals
        if heading:
            headed.add(n)
        if score >= 3:
            scored.append((score, n))
    cited = {e.citation.page for e in unit.evidence}
    best = [n for _, n in sorted(scored, key=lambda x: (-x[0], x[1]))[:PAGES_PER_UNIT]]
    headed &= set(best)
    pages = list(dict.fromkeys([*best, *overview, *sorted(cited)]))
    return pages, headed


def has_heading(text: str, name: str) -> bool:
    """The name stands as a short line on the page (a heading), not only inside running text."""
    pattern = mention(name)
    return any(pattern.search(ln.text) and len(ln.text.split()) <= len(name.split()) + HEADING_EXTRA_WORDS
               for ln in PageLines(text).lines)  # fmt: skip


def speaks_for(s: Sentence, unit: BusinessUnit, others: list[str], headed: set[int]) -> bool:
    """Names the unit; or, on the unit's own review pages, names no other unit."""
    if mention(unit.name).search(s.text):
        return True
    return s.page in headed and not any(mention(o).search(s.text) for o in others)


def cue_score(text: str, dimension: str) -> float:
    return sum(w for p, w in CUES[dimension] if p.search(text))


def score(s: Sentence, dimension: str, unit: BusinessUnit) -> float:
    total = sum(w for p, w in CUES[dimension] if p.search(s.text))
    if not total:
        return 0.0
    if NOISE.search(s.text):
        total -= 4
    if PERFORMANCE.search(s.text):
        total -= 3  # the year's results, not what the business is
    if s.figures_share > 0.25 or not 6 <= s.words <= 70:
        total -= 3  # a table row, a title, or a run-on of several OCR'd columns
    if dimension == "offering" and s.text.lstrip("-—–•* ").lower().startswith(unit.name.lower()):
        total += 2  # 'Civil Aerospace is a major manufacturer of ...'
    return total


def enrich(
    doc: DocumentText,
    units: list[BusinessUnit],
    overview: tuple[int, ...] = (),
    selector: SentenceSelector | None = None,
    group: str = "",
    reader: PassageReader | None = None,
    checker: Checker | None = None,
) -> dict[str, list[Answer]]:
    """{unit name: one Answer per dimension}. citation None = not stated in filing.
    `overview`: the document's business-description pages from step B. With a `selector`, the four
    hard dimensions are chosen by it (selector.py); without one, by cue scores alone."""
    out = {}
    for unit in units:
        others = [u.name for u in units if u is not unit]
        pages, headed = unit_pages(doc, unit, others, overview)
        candidates = [s for s in sentences(doc, pages)
                      if len(units) == 1 or speaks_for(s, unit, others, headed)]  # fmt: skip
        chosen = _llm_choice(selector, group, unit, candidates) if selector else {}
        passage = reader.read(doc, pages, group, unit.name, list(HARD)) if reader else {}

        def checked(dim: str, citation: Citation | None, text: str | None, method: str,
                    unit: BusinessUnit = unit) -> Answer | None:  # fmt: skip
            if citation is None or not text:
                return None
            if checker is not None and not checker.accepts(group, unit.name, dim, text):
                return None  # vetoed by the second model
            return Answer(dim, citation, 0.0, text, method + (f"+{checker.name}" if checker else ""))

        answers = []
        for dim in DIMENSIONS:
            own = unit.evidence[0]
            describes = cue_score(own.quote, "offering") >= OWN_EVIDENCE_OFFERING and not _LIST_OF_PARTS.search(
                own.quote
            )
            # the model extractor writes a description for every unit, so "has a
            # description" no longer means "its evidence defines it". The evidence answers 'offering' only when it
            # describes this unit and names no other unit (Shell's units all cite one list of segments).
            alone = not any(mention(o).search(own.quote) for o in others)
            if dim == "offering" and alone and (describes or (unit.description and len(units) == 1)):
                # the unit's own definition (step C): 'Swire Properties: the development and holding of ...', or
                # a single business's statement: 'engaged in a single class of business: the design, manufacture ...'
                answers.append(Answer(dim, own.citation, MIN_SCORE[dim], own.quote))
                continue
            if dim == "offering" and reader:  # no definition; the model reads the unit's pages
                c = reader.read(doc, pages, group, unit.name, ["offering"])["offering"]
                answers.append(checked(dim, c, _cited_text(doc, c), reader.name) or Answer(dim, None, 0.0))
                continue
            if dim in HARD and (selector or reader):
                # passage answer first, else the sentence selector's; each checked by a second model
                c = passage.get(dim)
                found = checked(dim, c, _cited_text(doc, c), reader.name) if reader else None
                if found is None and selector:
                    s = chosen.get(dim)
                    found = checked(dim, s.citation() if s else None, s.text if s else None, selector.name)
                answers.append(found or Answer(dim, None, 0.0))
                continue
            ranked = sorted(((score(s, dim, unit), -pages.index(s.page), s) for s in candidates),
                            key=lambda x: (x[0], x[1]), reverse=True)  # fmt: skip
            best = ranked[0] if ranked else None
            if best and best[0] >= MIN_SCORE[dim]:
                answers.append(Answer(dim, best[2].citation(), best[0], best[2].text))
            else:
                answers.append(Answer(dim, None, best[0] if best else 0.0))
        out[unit.name] = answers
    return out


def _llm_choice(selector: SentenceSelector, group: str, unit: BusinessUnit,
                candidates: list[Sentence]) -> dict[str, Sentence | None]:  # fmt: skip
    """The model chooses among the sentences that carry any cue for the four hard dimensions (the
    best LLM_CANDIDATES, shown in page order); sentences about pay, emissions or tables are left out."""

    def cues(s: Sentence) -> float:
        return max(sum(w for p, w in CUES[d] if p.search(s.text)) for d in HARD)

    pool = [s for s in candidates if not NOISE.search(s.text) and s.figures_share <= 0.25 and 6 <= s.words <= 80]
    if EMBEDDER is None:
        relevance = {id(s): cues(s) for s in pool}
        pool = [s for s in pool if relevance[id(s)] > 0]  # keyword cues decide what the model sees
    else:  # closeness in meaning to the four questions decides, keyword or not
        vectors = EMBEDDER([" ".join(s.text.split()) for s in pool] + [QUESTIONS[d] for d in HARD])
        questions = vectors[len(pool) :]
        relevance = {id(s): max(_cosine(v, q) for q in questions) for s, v in zip(pool, vectors, strict=False)}
    pool = sorted(sorted(pool, key=lambda s: relevance[id(s)], reverse=True)[:LLM_CANDIDATES],
                  key=lambda s: (s.page, s.start))  # fmt: skip
    picks = selector.select(group, unit.name, [s.text for s in pool])
    return {dim: (pool[i] if i is not None else None) for dim, i in picks.items()}


def _cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    na, nb = sum(x * x for x in a) ** 0.5, sum(y * y for y in b) ** 0.5
    return dot / (na * nb) if na and nb else 0.0


def _cited_text(doc: DocumentText, c: Citation | None) -> str | None:
    """The exact text a citation points at (as the Resolver will cut it), or None if it points at nothing."""
    if c is None or c.page not in doc.pages:
        return None
    lines = PageLines(doc.pages[c.page].text)
    try:
        start, end = lines.span(c.first_line, c.last_line)
    except IndexError:
        return None
    return lines.text[start:end]
