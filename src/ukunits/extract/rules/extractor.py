"""The rules extractor: finders report what the pages say; this policy decides the units.

Order of evidence, following eval/ANSWER_KEY_RULES.md:
  1. A list in the segment note ("three reportable segments: A, B and C"), checked against
     its stated count and against the table labels and definition lines of the same note.
  2. Otherwise, names the segment note both defines and tabulates, or tabulates repeatedly;
     for a revenue note split by class of business, its table rows.
  3. Central and residual items (Corporate, HQ, Other) and parts that left the group are
     set aside as excluded, never as units (rules 2 and 6).
  4. Regions are never units (rule 3). All-regional segments: units come from the business
     description, and the group is flagged geography_only. Some regional: the business
     segments stay and the regions are replaced by the businesses described beside them.
  5. One business: one unit named after the group (rule 4).
Every judgement that a reviewer should see is added to `flags`.
"""

from __future__ import annotations

import re
from collections import defaultdict

from ...domain.documents import DocumentText
from ...domain.evidence import MAX_LINES, Citation
from ...domain.units import DraftExcluded, DraftExtraction, DraftUnit
from ...locate.locator import LocatedDocument
from ...names import norm, same
from ..registry import register
from . import finders, vocab
from .finders import Candidate, PageView

SEG, BUS = "segment_note", "business_description"
_CITE_ORDER = {(SEG, "definition"): 0, (SEG, "list"): 1, (SEG, "table"): 2, (BUS, "definition"): 3,
               (BUS, "list"): 4, (BUS, "heading"): 5, (BUS, "provides"): 6, (SEG, "heading"): 7}  # fmt: skip


def short_name(group_name: str) -> str:
    """'J.C. Bamford Excavators Limited (JCB)' -> 'JCB'; 'Arup Group Limited' -> 'Arup'."""
    m = re.search(r"\(([^()]+)\)\s*$", group_name)
    if m:
        return m.group(1).strip()
    s = re.sub(r"\b(?:plc|p\.l\.c\.|limited|ltd|holdings?|group)\b\.?", "", group_name, flags=re.I)
    return re.sub(r"\s+", " ", s).strip(" ,.&") or group_name


def is_geography(name: str, brand: str) -> bool:
    """Every word is a region word, and at least one is a place on its own ('New Markets' is not)."""
    words = [w for w in norm(name).split() if w not in norm(brand).split()]
    return (
        bool(words) and all(w in vocab.GEOGRAPHY for w in words) and any(w not in vocab.WEAK_GEOGRAPHY for w in words)
    )


def is_non_unit(name: str) -> bool:
    return bool(vocab.NON_UNIT.match(norm(name)))


class _Pool:
    """All candidates, with lookups by name across finders, pages and readings."""

    def __init__(self, cands: list[Candidate]):
        self.cands = cands

    def matching(self, name: str, *, finder: str | None = None, role: str | None = None) -> list[Candidate]:
        return [
            c
            for c in self.cands
            if c.name
            and same(c.name, name)
            and (finder is None or c.finder == finder)
            and (role is None or c.role == role)
        ]

    def of(self, finder: str, role: str | None = None) -> list[Candidate]:
        return [c for c in self.cands if c.finder == finder and (role is None or c.role == role)]


def _dedupe(names: list[str]) -> list[str]:
    out: list[str] = []
    for n in names:
        if n and not any(same(n, o) for o in out):
            out.append(n)
    return out


@register("rules")
def _factory(**_deps) -> RulesExtractor:
    return RulesExtractor()


class RulesExtractor:
    name = "rules"

    def _views(self, doc: DocumentText, located: LocatedDocument, selected_only: bool) -> list[PageView]:
        role_of: dict[int, tuple[float, str]] = {}
        for p in located.pages:
            if (p.selected or not selected_only) and (p.page not in role_of or p.score > role_of[p.page][0]):
                role_of[p.page] = (p.score, p.role)
        views = []
        for page, (_, role) in sorted(role_of.items()):
            if (t := doc.page_text(page)) is not None:
                views.append(PageView.build(page, "primary", role, t.text))
            if (t := doc.page_text(page, "layout")) is not None:
                views.append(PageView.build(page, "layout", role, t.text, t.markdown or ""))
        return views

    def _best_list(self, pool: _Pool, role: str = SEG) -> tuple[list[str], list[Candidate], int | None, str]:
        """A list of parts on pages of `role` that holds together: its count fits, and the same
        names appear elsewhere (table rows, definitions). Off the segment note, a count is required."""
        statements: dict[tuple, list[Candidate]] = defaultdict(list)
        for c in pool.of("list", role):
            statements[(c.page, c.source, c.first_line, c.parts)].append(c)
        best, best_score = None, 0.0
        for items in statements.values():
            names = _dedupe([c.name for c in items])
            count = items[0].count
            support = sum(
                bool(pool.matching(n, finder="table", role=SEG) or pool.matching(n, finder="definition")) for n in names
            ) / len(names)
            score = 2 * support + (3 if count == len(names) else 0 if count is None else -3)
            score += 1 if "segment" in items[0].parts else 0
            score += 0.5 if items[0].source == "primary" else 0
            if role != SEG and count != len(names):
                continue
            if len(names) >= 1 and score > best_score:
                best, best_score = (names, items, count, items[0].parts), score
        return best if best and best_score >= 2 else ([], [], None, "")

    def _from_segment_tables(self, pool: _Pool, located: LocatedDocument, brand: str) -> list[str]:
        """Names the segment note tabulates more than once, or defines and tabulates; for a revenue
        note analysed by class of business, any row label."""
        by_class = {p.page for p in located.pages if p.role == SEG and any("class of business" in r for r in p.reasons)}
        counts: dict[str, set] = defaultdict(set)
        for c in pool.of("table", SEG):
            if is_geography(c.name, brand):
                continue
            key = next((k for k in counts if same(k, c.name)), c.name)
            counts[key].add((c.page, c.first_line, c.source))
        names = []
        for name, where in counts.items():
            primary_rows = {w for w in where if w[2] == "primary"} or where
            if (
                len(primary_rows) >= 2
                or pool.matching(name, finder="definition", role=SEG)
                or any(w[0] in by_class for w in where)
            ):
                names.append(name)
        return _dedupe(names)

    def _definition_run(self, pool: _Pool, brand: str, role: str = BUS, minimum: int = 3) -> list[str]:
        """Parts defined one after another the same way: '- Booker - Revenues are ...' in a segment
        note (2 or more), or '• Swire Coca-Cola: the manufacture ...' on a business page (3 or more)."""
        groups: dict[tuple, list[Candidate]] = defaultdict(list)
        for c in pool.of("definition", role):
            if role == SEG or (not is_geography(c.name, brand) and not is_non_unit(c.name)):
                groups[(c.page, c.source, c.sep)].append(c)  # segment regions go on to rule 3
        best: list[str] = []
        for cands in groups.values():
            cands.sort(key=lambda c: c.first_line)
            run = [cands[0]]
            for c in cands[1:]:
                run = [*run, c] if c.first_line - run[-1].last_line <= 6 else [c]
                if len(run) > len(best):
                    best = [x.name for x in run]
            if len(run) > len(best):
                best = [x.name for x in run]
        best = _dedupe(best)
        return best if len(best) >= minimum else []

    def _from_segment_note(self, pool: _Pool, located: LocatedDocument, brand: str) -> list[str]:
        """Without a list: the parts the segment note defines one after another, kept only when its
        tables back at least half of them, merged with the parts the tables name repeatedly."""
        defined = self._definition_run(pool, brand, SEG, 2)
        tabled = self._from_segment_tables(pool, located, brand)
        any_table = {c.name for c in pool.of("table", SEG)}
        backed = [n for n in defined if any(same(n, t) for t in any_table)]
        if defined and len(backed) * 2 >= len(defined):
            return _dedupe(defined + tabled)
        return tabled

    def _canonical(self, pool: _Pool, name: str, word_counts: dict[str, int]) -> str:
        """The spelling to report. An OCR slip ('Personat Care') makes a word that occurs almost
        nowhere else on the pages, so spellings are ranked by their rarest word's frequency first,
        then by how many finders used them."""
        votes: dict[str, float] = defaultdict(float)
        for c in pool.matching(name):
            votes[c.name] += (2 if c.finder in ("list", "definition") else 1) + (0.5 if c.source == "primary" else 0)

        def rarest(spelling: str) -> int:
            return min((word_counts.get(w, 0) for w in norm(spelling).split()), default=0)

        # then a capitalised spelling (a heading, 'Health insurance') over one from running text, then the
        # shortest (not a subsidiary's brand-prefixed name, 'Bupa Health insurance'), then the most used
        return (
            max(votes, key=lambda k: (rarest(k), k[:1].isupper(), -len(k.split()), votes[k], k == name))
            if votes
            else name
        )

    def _business_description(self, pool: _Pool, brand: str, anchors: list[str]) -> list[str]:
        """Units for regional segments (rule 3): what the business description names as parts.

        With an anchor (a business segment already found, e.g. Booker), its siblings: names
        defined the same way on the same page. Without one, names that at least two kinds of
        evidence agree on (a table row in the segment note, a heading, a list, a definition)."""
        for a in anchors:
            for c in pool.matching(a, finder="definition", role=BUS):
                sibs = [s.name for s in pool.of("definition", BUS) if s.page == c.page and s.source == c.source]
                sibs = [s for s in _dedupe(sibs) if not is_geography(s, brand) and not is_non_unit(s)]
                if len(sibs) >= 2:
                    return sibs
        votes: dict[str, set] = defaultdict(set)
        for c in pool.cands:
            if not c.name or is_geography(c.name, brand) or is_non_unit(c.name):
                continue
            if c.finder == "table":
                kind = "table" if c.role == SEG else None
            else:
                kind = c.finder if (c.role == BUS or c.finder == "provides") else None
                if c.finder == "list" and not c.count:
                    kind = None  # an uncounted list on a business page is too weak to vote
            if kind in (None, "count", "single"):
                continue
            key = next((k for k in votes if same(k, c.name)), c.name)
            votes[key].add(kind)
        agreed = [n for n, kinds in votes.items() if len(kinds) >= 2]
        run = self._definition_run(pool, brand)  # 'Tesco is a ...', 'One Stop is a ...', 'Booker is the ...'
        if run and len(run) > len(agreed) and all(any(same(a, r) for r in run) for a in agreed):
            return run  # the run names everything the votes agree on, and more
        if agreed or run:
            return agreed or run
        # The segment note tabulates the parts the business description counts:
        # revenue rows for five sectors, and "five key sectors" up front (Compass).
        tabled = [n for n, kinds in votes.items() if "table" in kinds]
        stated = {c.count for c in pool.of("count", BUS) if c.count}
        return tabled if len(tabled) in stated else []

    def _citations(self, pool: _Pool, doc: DocumentText, name: str, limit: int = 2) -> list[Citation]:
        found = sorted(
            pool.matching(name),
            key=lambda c: (_CITE_ORDER.get((c.role, c.finder), 9), c.source != "primary", c.page, c.first_line),
        )
        out, seen = [], set()
        for c in found:
            key = (c.page, c.source, c.first_line)
            if key in seen or (c.role, c.finder) not in _CITE_ORDER:
                continue
            seen.add(key)
            last = c.first_line if c.source == "layout" else c.last_line  # Docling lines are whole paragraphs
            out.append(
                Citation(
                    doc_sha256=doc.doc_sha256,
                    page=c.page,
                    first_line=c.first_line,
                    last_line=min(last, c.first_line + MAX_LINES - 1),
                    source=c.source,
                )
            )
            if len(out) == limit:
                break
        return out

    def _activity_statement(self, doc: DocumentText, views: list[PageView]) -> Citation | None:
        """For a single business: the group's own words on what it does, under 'Principal activities'
        (or 'What we do'): that heading line and the sentence after it."""
        for v in views:
            if v.role != BUS or v.source != "primary":
                continue
            for ln in v.lines.lines:
                if re.match(r"^(?:principal\s+activit(?:y|ies)|what\s+we\s+do)\b", ln.text, re.I):
                    last = min(ln.n + 3, len(v.lines))
                    return Citation(doc_sha256=doc.doc_sha256, page=v.page, first_line=ln.n, last_line=last)
        return None

    def _joint_venture(self, pool: _Pool, name: str) -> bool:
        """Every reading that defines the part calls it a joint venture (one reading alone can run
        two columns together and borrow a neighbour's words)."""
        defs = [c for c in pool.matching(name, finder="definition") if c.detail]
        return bool(defs) and all("joint venture" in c.detail.lower() for c in defs)

    def _description(self, pool: _Pool, name: str) -> str:
        for role in (SEG, BUS):
            for c in pool.matching(name, finder="definition", role=role):
                if c.detail:
                    return re.sub(r"\s+", " ", c.detail).strip()[:400]
        return ""

    def _discontinued(self, views: list[PageView], name: str) -> bool:
        text = " ".join(v.lines.text for v in views if v.role == SEG)
        esc = re.escape(name).replace(r"\ ", r"\s+")
        return any(re.search(p.format(name=esc), text, re.I) for p in vocab.DISCONTINUED)

    def extract(self, doc: DocumentText, located: LocatedDocument, group_name: str) -> DraftExtraction:
        brand = short_name(group_name)
        views = self._views(doc, located, selected_only=True)
        pool = _Pool([c for v in views for f in finders.FINDERS for c in f(v)])
        flags: list[str] = []

        single = pool.of("single")
        names, _, count, parts = self._best_list(pool)
        how = "segment note list"
        reported = [c.count for c in pool.of("count", SEG) if c.count and "segment" in c.parts]
        reported_n = max(set(reported), key=reported.count) if reported else None
        if names and reported_n and len(names) != reported_n:
            # the list is about something else (a planned restructure); the note's definitions match its count
            defined = self._definition_run(pool, brand, SEG, 2)
            if len(defined) == reported_n:
                names, count, parts, how = defined, reported_n, "", "segment note definitions"
        if not names and not single:
            names, count, parts, how = self._from_segment_note(pool, located, brand), None, "", "segment note"
        if not names and not single:
            names, _, count, parts = self._best_list(pool, BUS)
            how = "business description list"
        if not names and not single:
            names, count, parts, how = self._definition_run(pool, brand), None, "", "business description definitions"
        if not names:
            stated = [c for c in pool.of("count", SEG) if c.count]
            count = stated[0].count if stated else None

        excluded = [
            DraftExcluded(
                name=n,
                reason="central or residual item, not a business (rule 2)",
                citations=self._citations(pool, doc, n, 1),
            )
            for n in names
            if is_non_unit(n)
        ]
        names = [n for n in names if not is_non_unit(n)]
        if count and excluded and len(names) + len(excluded) == count:
            count = len(names)  # "six reporting segments" including HQ
        gone = [n for n in names if self._discontinued(views, n)]
        excluded += [
            DraftExcluded(
                name=n,
                reason="left the group: demerged, sold or discontinued (rule 6)",
                citations=self._citations(pool, doc, n, 1),
            )
            for n in gone
        ]
        names = [n for n in names if n not in gone]

        geo = [n for n in names if is_geography(n, brand)]
        reporting = "business_line"
        if names and geo:
            business = [n for n in names if n not in geo]
            described = self._business_description(pool, brand, anchors=business)
            excluded += [
                DraftExcluded(
                    name=n, reason="region, never a unit (rule 3)", citations=self._citations(pool, doc, n, 1)
                )
                for n in geo
            ]
            if not described:
                flags.append("regional_segments_but_no_business_description_found")
                described = geo
            joint = [n for n in described if self._joint_venture(pool, n) and not any(same(n, b) for b in business)]
            excluded += [
                DraftExcluded(
                    name=n,
                    reason="joint venture, not controlled by the group",
                    citations=self._citations(pool, doc, n, 1),
                )
                for n in joint
            ]
            names = _dedupe(business + [n for n in described if n not in joint])
            stated = {c.count for c in pool.of("count", BUS) if c.count}
            count = len(names) if len(names) in stated else None  # the regions' count no longer applies
            reporting = "mixed" if business else "geography_only"
            flags.append(f"{reporting}: units taken from the business description")
            how = "business description"

        if not names and (single or not any(p.role == SEG and p.selected and p.score >= 10 for p in located.pages)):
            names = [brand]
            reporting = "single_business"
            how = "single business statement" if single else "single business by default"
            if not single:
                flags.append("single_business_by_default: no segment note or list of parts found")
        elif len(names) == 1:
            reporting = "single_business"

        word_counts: dict[str, int] = defaultdict(int)
        for v in views:
            for w in norm(v.lines.text).split():
                word_counts[w] += 1
        names = _dedupe([self._canonical(pool, n, word_counts) for n in names])
        units = []
        for n in names:
            cites = self._citations(pool, doc, n)
            if n == brand and reporting == "single_business" and not cites:
                if single:  # 'engaged in a single class of business'
                    c = single[0]
                    cites = [
                        Citation(
                            doc_sha256=doc.doc_sha256,
                            page=c.page,
                            first_line=c.first_line,
                            last_line=min(c.last_line + 1, c.first_line + MAX_LINES - 1),
                            source=c.source,
                        )
                    ]
                elif statement := self._activity_statement(doc, views):  # 'Principal activities: The Group ...'
                    cites = [statement]
            basis = "product" if parts and vocab.PRODUCT_PARTS.search(parts) else "business_line"
            if is_geography(n, brand):
                basis = "geography"
            units.append(DraftUnit(name=n, description=self._description(pool, n), basis=basis, citations=cites))

        if count and len(units) != count and reporting != "single_business":
            flags.append(f"count_mismatch: filing states {count}, found {len(units)}")
        if not units:
            flags.append("no_units_found")
        flags.append(f"units_from: {how}")
        return DraftExtraction(
            doc_sha256=doc.doc_sha256,
            extractor=self.name,
            reporting_basis=reporting if units else "none_found",
            units=units,
            excluded=excluded,
            flags=flags,
        )
