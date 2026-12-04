"""Find the pages a unit extractor should read, by scoring every page against each role.

Rules only: page text in, ranked pages out, each with the reasons it scored. Every
document is scored on its own, so this runs per filing and scales out trivially.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from . import signals
from .roles import FRONT_SHARE, PENALTIES, ROLES, Role

HEADING_MAX_CHARS = 90  # a line longer than this is running text, not a heading
RUNNING_HEAD_LINES = 6  # penalties look only at a page's first lines (its running head)
RUNNERS_UP = 3  # lower-ranked pages kept per role, for the extractor to fall back on


class LocatedPage(BaseModel):
    model_config = ConfigDict(frozen=True)

    page: int = Field(ge=1)
    role: str
    score: float
    rank: int = Field(ge=1, description="1 = best page for this role in this document")
    selected: bool = Field(description="True = a key page the extractor reads first")
    reasons: list[str]


class LocatedDocument(BaseModel):
    model_config = ConfigDict(frozen=True)

    doc_sha256: str
    pages: list[LocatedPage]

    def selected_pages(self) -> list[int]:
        return sorted({p.page for p in self.pages if p.selected})

    def all_pages(self) -> list[int]:
        return sorted({p.page for p in self.pages})


def score_page(text: str, role: Role) -> tuple[float, list[str]]:
    ls = signals.lines(text)
    short = [line for line in ls if len(line) <= HEADING_MAX_CHARS]
    score, reasons = 0.0, []
    for p in role.headings:
        if any(p.regex.search(line) for line in short):
            score += p.weight
            reasons.append(f"heading: {p.name} (+{p.weight:g})")
    for p in role.body:
        n = min(len(p.regex.findall(text)), p.cap)
        if n:
            score += n * p.weight
            reasons.append(f"text: {p.name} x{n} (+{n * p.weight:g})")
    if score:
        for p in PENALTIES:
            if any(p.regex.search(line) for line in ls[:RUNNING_HEAD_LINES]):
                score += p.weight
                reasons.append(f"penalty: {p.name} ({p.weight:g})")
    return round(score, 2), reasons


def locate(doc_sha256: str, page_texts: dict[int, str]) -> LocatedDocument:
    """Rank pages per role; keep `role.keep` selected pages plus a few runners-up.

    A selected page pulls in the next page when that page scores for the same role:
    segment tables run over a page, and "At a glance" is often a two-page spread.
    """
    contents = {n for n, t in page_texts.items() if signals.is_contents_page(t)}
    out: list[LocatedPage] = []
    for role in ROLES:
        scored = []
        for n, text in page_texts.items():
            if n in contents:
                continue
            s, why = score_page(text, role)
            if s and role.front_bonus and n <= max(1, FRONT_SHARE * len(page_texts)):
                s += role.front_bonus
                why = [*why, f"front of document (+{role.front_bonus:g})"]
            if s >= role.min_score:
                scored.append((s, n, why))
        scored.sort(key=lambda x: (-x[0], x[1]))
        selected = {n for _, n, _ in scored[: role.keep]}
        scored_pages = {n for _, n, _ in scored}
        selected |= {n + 1 for n in list(selected) if n + 1 in scored_pages}
        selected |= {n + 1 for n in list(selected) if n + 2 in selected}  # a note does not skip a page
        for rank, (s, n, why) in enumerate(scored[: role.keep + RUNNERS_UP], start=1):
            out.append(LocatedPage(page=n, role=role.name, score=s, rank=rank, selected=n in selected, reasons=why))
        kept = {p.page for p in out if p.role == role.name}
        for s, n, why in scored:  # continuation pages ranked lower than the cut still get recorded
            if n in selected and n not in kept:
                out.append(
                    LocatedPage(
                        page=n,
                        role=role.name,
                        score=s,
                        rank=len(kept) + 1,
                        selected=True,
                        reasons=[*why, "continues the selected note"],
                    )
                )
                kept.add(n)
    return LocatedDocument(doc_sha256=doc_sha256, pages=out)
