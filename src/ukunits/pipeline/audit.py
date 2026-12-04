"""Audit the results file against the filings' stored text: does anything in it not come from a filing?

Every unit, dimension answer and change record carries a page and a quote. Here each quote is looked up word
for word (spacing aside) on the page of the filing it names, in the text the read step stored (the OCR reading
or the layout reading of that page), and each unit's name must appear in its own quote, allowing an OCR slip.
The one exception is rule 4: a group's only unit may be named after the group (a single-business group, or one
whose segments are only regions), so its name need not be in the quote.
No model is called; a failure means the results file says something the filing text does not.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable

from ..extract.checks import group_brand, name_in_text
from ..names import same

PageText = Callable[[str, int], list[str]]  # (transaction_id, page) -> the stored readings of that page


def _flat(s: str) -> str:
    return " ".join(s.split())


def audit(records: list[dict], page_texts: PageText) -> dict:
    """Counts per kind of quote ([checked, found in the filing]), unit-name counts, and each failure."""
    quotes = {"unit": [0, 0], "dimension": [0, 0], "change": [0, 0]}
    names = Counter()
    failures: list[str] = []

    def found(kind: str, record: dict, year: str, cited: dict, where: str) -> None:
        quotes[kind][0] += 1
        acc = (record.get("accounts") or {}).get(year)
        texts = page_texts(acc["transaction_id"], cited["page"]) if acc else []
        if any(_flat(cited["quote"]) in _flat(t) for t in texts):
            quotes[kind][1] += 1
        else:
            failures.append(f"{kind} quote not on page {cited['page']} of its filing: {where}")

    units = [r for r in records if r.get("unit")]
    current = Counter(r["group"]["company_number"] for r in units
                      if (r.get("change_vs_prior") or {}).get("kind") != "removed")  # fmt: skip
    for r in units:
        unit, where = r["unit"], f"{r['group']['name']} / {r['unit']['name']}"
        src = r.get("source") or {}
        if not src.get("quote"):
            failures.append(f"unit without a source quote: {where}")
            continue
        found("unit", r, src["filing"], src, where)
        sole = current[r["group"]["company_number"]] == 1 and same(unit["name"], group_brand(r["group"]["name"]))
        if name_in_text(unit["name"], src["quote"]):
            names["in their own quote"] += 1
        elif sole:
            names["named after the group (rule 4)"] += 1
        else:
            names["not in their quote"] += 1
            failures.append(f"unit name not in its own quote: {where}")
        for dim, a in (r.get("dimensions") or {}).items():
            if a.get("quote"):
                found("dimension", r, "latest", a, f"{where} / {dim}")
        ch = r.get("change_vs_prior") or {}
        if ch.get("quote"):
            found("change", r, ch["filing"], ch, f"{where} / change")
    return {"quotes": quotes, "names": dict(names), "failures": failures}


def report(result: dict) -> str:
    q, n = result["quotes"], result["names"]
    lines = ["Every quote in the results file, looked up in the filing text it cites:",
             f"  {'quote':12s} {'checked':>8s} {'found':>8s} {'not found':>10s}"]  # fmt: skip
    for kind, (checked, ok) in q.items():
        lines.append(f"  {kind:12s} {checked:8d} {ok:8d} {checked - ok:10d}")
    lines.append("Unit names: " + ", ".join(f"{v} {k}" for k, v in n.items()))
    made_up = len(result["failures"])
    lines.append(f"Made up (a quote or unit name not in the filing): {made_up}")
    lines += [f"  - {f}" for f in result["failures"]]
    return "\n".join(lines)
