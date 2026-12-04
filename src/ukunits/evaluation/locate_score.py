"""Score step B against the answer key: does locate find the pages the key's evidence is on?

Per document, the key's pages are split by what they evidence:
  unit        a unit's own quote (latest year) or an unchanged/renamed unit's quote (prior year)
  count       a statement of how many units there are
  change      evidence for a change (a demerger, a disposal), often outside the two roles
`selected` = among the key pages the extractor reads first; `located` = also among runners-up.

Also scored: of the pages where our OCR text fails to support a key quote (eval/key_check.json),
how many the Docling plan re-reads, and with which trigger.
"""

from __future__ import annotations


def targets(group: dict) -> dict[str, dict[int, set[str]]]:
    """{document path: {page: {kinds}}} for one answer-key group."""
    latest, prior = group["source"]["path"], group["prior_year"]["path"]
    out: dict[str, dict[int, set[str]]] = {latest: {}, prior: {}}

    def add(path: str, page: int, kind: str) -> None:
        out[path].setdefault(page, set()).add(kind)

    for u in group["units"]:
        add(latest, u["page"], "unit")
    if group.get("unit_count_statement"):
        add(latest, group["unit_count_statement"]["page"], "count")
    if group["prior_year"].get("unit_count_statement"):
        add(prior, group["prior_year"]["unit_count_statement"]["page"], "count")
    for c in group["prior_year"]["changes"]:
        path = prior if c["doc"] == "prior" else latest
        add(path, c["page"], "unit" if c["change"] in ("unchanged", "renamed") else "change")
    return out


def score(key: dict, located: dict, key_check_rows: list[dict] | None = None) -> dict:
    by_path = {d["path"]: d for d in located["documents"]}
    rows = []
    for g in key["groups"]:
        for path, pages in targets(g).items():
            d = by_path.get(path)
            if d is None:
                continue
            selected = {p["page"] for p in d["pages"] if p["selected"]}
            anywhere = {p["page"] for p in d["pages"]}
            for page, kinds in sorted(pages.items()):
                rows.append(
                    {
                        "group": g["group_name"],
                        "doc": d["role"],
                        "page": page,
                        "kinds": sorted(kinds),
                        "selected": page in selected,
                        "located": page in anywhere,
                    }
                )
    summary = {}
    for kind in ("unit", "count", "change"):
        rs = [r for r in rows if kind in r["kinds"]]
        summary[kind] = {
            "pages": len(rs),
            "selected": sum(r["selected"] for r in rs),
            "located": sum(r["located"] for r in rs),
        }
    docs = [d for d in located["documents"] if d["path"] in {p for g in key["groups"] for p in targets(g)}]
    summary["selected_pages_per_document"] = round(
        sum(len({p["page"] for p in d["pages"] if p["selected"]}) for d in docs) / max(len(docs), 1), 1
    )
    summary["docling_pages_per_document"] = round(
        sum(len(d.get("layout_plan", [])) for d in docs) / max(len(docs), 1), 1
    )

    hard_pages = []
    groups = {g["group_name"] for g in key["groups"]}
    for (path, page), group in sorted(
        {
            (r["path"], r["page"]): r["group_name"]
            for r in key_check_rows or []
            if not r["found"] and r["group_name"] in groups
        }.items()
    ):
        d = by_path.get(path)
        plan = {j["page"]: j["triggers"] for j in (d or {}).get("layout_plan", [])}
        hard_pages.append(
            {"group": group, "page": page, "doc": d["role"] if d else "?", "triggers": plan.get(page, [])}
        )
    summary["hard_pages_sent_to_docling"] = f"{sum(bool(h['triggers']) for h in hard_pages)}/{len(hard_pages)}"
    return {"summary": summary, "pages": rows, "hard_pages": hard_pages}
