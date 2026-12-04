"""Check every quote in the answer key against the OCR text of the page it cites.

This answers: "is what a human read on the page image actually present in our page
text?" A low score means either the key cites the wrong page or quote, or OCR misread
that passage badly; both need a look before the key is used to score the pipeline.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path

from ..documents import layout, pagetext
from ..evidence.quotes import DEFAULT_THRESHOLD, find_quote


@dataclass(frozen=True)
class Evidence:
    group_id: int
    group_name: str
    kind: str  # unit | dimension | count_statement | change | excluded | parent
    label: str
    doc: str  # latest | prior | other (a third filing, path given on the item)
    filer: str
    path: str
    page: int
    quote: str


def evidence_items(g: dict) -> list[Evidence]:
    """Every quote in one answer-key group, with the document it belongs to."""
    filer = g["source"]["filer_company_number"]
    paths = {"latest": g["source"]["path"], "prior": g["prior_year"]["path"]}

    def ev(kind: str, label: str, doc: str, item: dict) -> Evidence:
        return Evidence(
            g["group_id"],
            g["group_name"],
            kind,
            label,
            doc,
            item.get("filer_company_number", filer),  # quotes from a third filing name it themselves
            item.get("path", paths.get(doc, "")),
            item["page"],
            item["quote"],
        )

    items = []
    for u in g["units"]:
        items.append(ev("unit", u["name"], "latest", u))
        for dim, d in (u.get("dimensions") or {}).items():
            if d.get("quote"):
                items.append(ev("dimension", f"{u['name']}: {dim}", "latest", d))
    if s := g.get("unit_count_statement"):
        items.append(ev("count_statement", "latest count", "latest", s))
    if s := g["prior_year"].get("unit_count_statement"):
        items.append(ev("count_statement", "prior count", "prior", s))
    for c in g["prior_year"]["changes"]:
        items.append(ev("change", f"{c['change']}: {', '.join(c['from'] or c['to'])}", c["doc"], c))
    items += [ev("excluded", e["name"], "latest", e) for e in g.get("excluded", []) if e.get("quote")]
    for q in (g.get("parent_decision") or {}).get("evidence", []):
        items.append(ev("parent", f"parent: {q['filer_company_number']}", "other", q))
    return items


def check(
    key: dict, text_dir: Path, threshold: float = DEFAULT_THRESHOLD, layout_dir: Path | None = None
) -> list[dict]:
    """One row per key quote. `found` = supported by the primary reading (OCR / text layer / iXBRL).

    With `layout_dir`, a page that also has a trusted Docling reading is scored against it too:
    `layout_score`, and `found_any` = supported by either reading.
    """
    rows, cache, second = [], {}, {}
    for g in key["groups"]:
        for e in evidence_items(g):
            if e.path not in cache:
                cache[e.path] = pagetext.load(pagetext.text_path(text_dir, e.filer, e.path))[1]
                second[e.path] = layout.load(layout.layout_path(layout_dir, e.filer, e.path)) if layout_dir else {}
            page = cache[e.path].get(e.page)
            if page is None:
                rows.append({**asdict(e), "score": 0.0, "found": False, "problem": "page not in text"})
                continue
            m = find_quote(e.quote, page["text"])
            alt = second[e.path].get(e.page)
            alt_score = find_quote(e.quote, alt["text"]).score if alt and alt["trusted"] else None
            rows.append(
                {
                    **asdict(e),
                    "score": m.score,
                    "found": m.found(threshold),
                    "layout_score": alt_score,
                    "found_any": m.found(threshold) or (alt_score is not None and alt_score >= threshold),
                    "span": [m.start, m.end],
                    "page_text": page["text"],
                    "page_method": page["method"],
                    "page_conf": page.get("mean_conf"),
                }
            )
    return rows
