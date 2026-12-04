"""Score step C against the answer key: the right units, the right basis, evidence on the right page.

Per group and per year (latest from `units`, prior from `prior_year.units`):
  found     key units the extractor also returned (names compared allowing OCR slips and '&'/'and')
  extra     units returned that the key does not have
  basis     latest year's reporting_basis equals the key's
  on_page   found units with at least one piece of evidence on the page the key cites (latest only)
"""

from __future__ import annotations

from ..extract.checks import group_brand
from ..names import same_unit

Pairs = list[tuple[str, dict]]


def _match(key_names: list[str], got: list[dict], brand: str = "") -> tuple[Pairs, list[str], list[str]]:
    pairs, left = [], list(got)
    for k in key_names:
        hit = next((u for u in left if same_unit(u["name"], k, brand)), None)
        if hit:
            pairs.append((k, hit))
            left.remove(hit)
    missing = [k for k in key_names if k not in {p[0] for p in pairs}]
    return pairs, missing, [u["name"] for u in left]


def score(key: dict, extracted: dict) -> dict:
    by_path = {d["path"]: d for d in extracted["documents"]}
    rows = []
    for g in key["groups"]:
        for year, path, names in (
            ("latest", g["source"]["path"], [u["name"] for u in g["units"]]),
            ("prior", g["prior_year"]["path"], g["prior_year"]["units"]),
        ):
            d = by_path.get(path)
            if d is None:
                continue
            pairs, missing, extra = _match(names, d["units"], group_brand(g["group_name"]))
            row = {
                "group": g["group_name"],
                "year": year,
                "key": len(names),
                "found": len(pairs),
                "missing": missing,
                "extra": extra,
                "basis_got": d["reporting_basis"],
                "flags": d["flags"],
            }
            if year == "latest":
                key_page = {u["name"]: u["page"] for u in g["units"]}
                row["basis_key"] = g["reporting_basis"]
                row["on_page"] = sum(any(e["citation"]["page"] == key_page[k] for e in u["evidence"]) for k, u in pairs)
            rows.append(row)
    total = lambda f, ys=("latest", "prior"): sum(r[f] for r in rows if r["year"] in ys)  # noqa: E731
    extra = lambda ys: sum(len(r["extra"]) for r in rows if r["year"] in ys)  # noqa: E731
    summary = {
        y: {
            "units_in_key": total("key", (y,)),
            "found": total("found", (y,)),
            "extra": extra((y,)),
            "groups_exact": sum(r["found"] == r["key"] and not r["extra"] for r in rows if r["year"] == y),
            "groups": sum(r["year"] == y for r in rows),
        }
        for y in ("latest", "prior")
    }
    latest = [r for r in rows if r["year"] == "latest"]
    summary["latest"]["basis_correct"] = sum(r["basis_got"] == r["basis_key"] for r in latest)
    summary["latest"]["evidence_on_key_page"] = sum(r["on_page"] for r in latest)
    return {"summary": summary, "groups": rows}
