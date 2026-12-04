"""Step D: how a group's units changed since the prior year, each change backed by the filing's words.

1. Units with the same name in both years (allowing OCR slips and '&'/'and') are `unchanged`;
   a description worded differently is still unchanged (the brief).
2. What does not match is explained from the latest filing (or, failing that, the prior one):
   a sentence naming the unit next to a word that says what happened.
     split    a prior unit named in one sentence with two or more new units
     merged   a new unit named in one sentence with two or more prior units
     renamed  a prior and a new unit in one sentence with 'renamed', 'previously known as', ...
     removed  a prior unit with 'demerged', 'sold', 'discontinued', 'no longer', ...
     added    a new unit with 'new segment', 'acquired', 'now a separate', ...
3. A removal or addition with no explaining sentence is still reported, flagged for review;
   one of each is flagged `possible_rename`. A rename is never guessed without the filing's words.
"""

from __future__ import annotations

import re

from ..domain.changes import DraftChange
from ..domain.documents import DocumentText
from ..domain.units import BusinessUnit
from ..evidence.sentences import Sentence, sentences
from ..names import mention, norm, same

WORDS = {
    "removed": r"de-?merg|dispos|divest|\bsold\b|\bsale\s+of\b|discontinued|no\s+longer|\bexit(?:ed)?\b|spun\s+off"
    r"|spin-?off|held\s+for\s+sale|transactions?\s+(?:was|were|has\s+been|have\s+been)\s+completed",
    "renamed": r"renamed|previously\s+(?:known|reported|called|named)\s+as|formerly|now\s+known\s+as|rebrand",
    "merged": r"\bmerg|\bcombin|brought\s+together|integrated\s+into|consolidated\s+into",
    "split": r"\bsplit\b|separat|no\s+longer\s+a\s+standalone|moved\s+from\s+\w+\s+(?:divisions|segments)\s+to",
    "added": r"new\s+(?:operating\s+|reportable\s+)?segment|acquir|acquisition|now\s+a\s+separate|launched",
}
_WORDS = {k: re.compile(v, re.I) for k, v in WORDS.items()}


def _rank(s: Sentence, prefer: set[tuple[str, int]]) -> tuple:
    """Best explanation first: words rather than a run of figures (a table row), then in the
    segment note, then a sentence of normal length (not a run of titles), then the earliest page."""
    return (s.figures_share > 0.25, (s.doc_sha256, s.page) not in prefer, not 8 <= s.words <= 80, s.page)


def _explaining(sents: list[Sentence], name: str, kind: str, prefer: set[tuple[str, int]]) -> tuple | None:
    pattern = mention(name)
    hits = [(s, m) for s in sents if (m := pattern.search(s.text)) and _WORDS[kind].search(s.text)]
    return min(hits, key=lambda h: _rank(h[0], prefer)) if hits else None


_STOP = {
    "and",
    "the",
    "of",
    "for",
    "in",
    "a",
    "an",
    "to",
    "operations",
    "services",
    "segment",
    "division",
    "business",
    "businesses",
    "group",
    "limited",
    "plc",
    "activities",
}


def _contained(a: str, b: str) -> bool:
    """Every content word of one name is in the other ('Marine' / 'Bibby Marine'), after exact matches."""
    x, y = ({w for w in norm(n).split() if w not in _STOP} for n in (a, b))
    return bool(x) and bool(y) and (x <= y or y <= x)


def _named(s: Sentence, names: list[str]) -> list[str]:
    return [n for n in names if mention(n).search(s.text)]


def compare(
    latest: list[BusinessUnit],
    prior: list[BusinessUnit],
    latest_doc: DocumentText,
    prior_doc: DocumentText,
    prefer: set[tuple[str, int]] = frozenset(),
) -> list[DraftChange]:
    """`prefer`: (document, page) pairs where explanations are most authoritative (the segment notes)."""
    changes: list[DraftChange] = []
    left_prior, left_latest = list(prior), list(latest)

    for p in prior:  # 1. same unit in both years
        hit = next((u for u in left_latest if same(u.name, p.name)), None)
        if hit:
            flags = [] if norm(hit.name) == norm(p.name) else ["name_spelled_differently"]
            if hit.description and p.description and norm(hit.description) != norm(p.description):
                flags.append("description_reworded")
            changes.append(DraftChange(kind="unchanged", from_=[p.name], to=[hit.name], flags=flags,
                                       citations=[p.evidence[0].citation]))  # fmt: skip
            left_prior.remove(p)
            left_latest.remove(hit)

    P, L = [u.name for u in left_prior], [u.name for u in left_latest]
    # explanations from the second reading where there is one (columns kept apart), never glued to a table row
    latest_s = sorted(sentences(latest_doc, second_reading=True, table_breaks=True), key=lambda s: _rank(s, prefer))
    prior_s = sorted(sentences(prior_doc, second_reading=True, table_breaks=True), key=lambda s: _rank(s, prefer))

    def take(kind: str, frm: list[str], to: list[str], s: Sentence, m: re.Match) -> None:
        changes.append(DraftChange(kind=kind, from_=frm, to=to, citations=[s.citation(m)]))
        for n in frm:
            P.remove(n)
        for n in to:
            L.remove(n)

    for p in list(P):  # 2. split: one prior unit, two or more new ones, in one sentence
        for s in latest_s:
            if (m := mention(p).search(s.text)) and len(new := _named(s, L)) >= 2 and _WORDS["split"].search(s.text):
                take("split", [p], new, s, m)
                break
    for n in list(L):  # merged: one new unit, two or more prior ones
        for s in latest_s:
            if (m := mention(n).search(s.text)) and len(old := _named(s, P)) >= 2 and _WORDS["merged"].search(s.text):
                take("merged", old, [n], s, m)
                break
    for p in list(P):  # renamed: the filing says so
        for s in latest_s + prior_s:
            if (m := mention(p).search(s.text)) and _WORDS["renamed"].search(s.text) and len(new := _named(s, L)) == 1:
                take("renamed", [p], new, s, m)
                break

    # 2b. left over on both sides, nothing in the filing explains it, and one name is the other with words
    # added ('Bus' / 'Bus operations', 'Marine' / 'Bibby Marine'), one to one: the same unit, spelled differently
    for p in list(P):
        hits = [n for n in L if _contained(n, p)]
        one_to_one = len(hits) == 1 and sum(_contained(hits[0], q) for q in P) == 1
        if one_to_one and not (_explaining(latest_s, p, "removed", prefer)
                               or _explaining(latest_s, hits[0], "added", prefer)):  # fmt: skip
            unit = next(u for u in left_prior if u.name == p)
            changes.append(DraftChange(kind="unchanged", from_=[p], to=[hits[0]],
                                       flags=["name_spelled_differently", "matched_by_contained_words"],
                                       citations=[unit.evidence[0].citation]))  # fmt: skip
            P.remove(p)
            L.remove(hits[0])

    unexplained = []
    for p in P:  # 3. removed
        found = _explaining(latest_s, p, "removed", prefer) or _explaining(prior_s, p, "removed", prefer)
        unit = next(u for u in left_prior if u.name == p)
        if found:
            changes.append(DraftChange(kind="removed", from_=[p], to=[], citations=[found[0].citation(found[1])]))
        else:
            unexplained.append(len(changes))
            changes.append(DraftChange(kind="removed", from_=[p], to=[], citations=[unit.evidence[0].citation],
                                       flags=["no_explanation_found"]))  # fmt: skip
    for n in L:  # added
        found = _explaining(latest_s, n, "added", prefer)
        unit = next(u for u in left_latest if u.name == n)
        if found:
            changes.append(DraftChange(kind="added", from_=[], to=[n], citations=[found[0].citation(found[1])]))
        else:
            unexplained.append(len(changes))
            changes.append(DraftChange(kind="added", from_=[], to=[n], citations=[unit.evidence[0].citation],
                                       flags=["no_explanation_found"]))  # fmt: skip
    kinds = [changes[i].kind for i in unexplained]
    if sorted(kinds) == ["added", "removed"]:  # one unit went, one came, nothing says why
        for i in unexplained:
            changes[i] = changes[i].model_copy(update={"flags": [*changes[i].flags, "possible_rename"]})
    return changes
