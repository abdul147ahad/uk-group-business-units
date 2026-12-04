"""Score step D against the answer key's prior-year changes.

A predicted change matches a key change when the kind is the same and the unit names on both
sides match (allowing spelling differences). Reported separately: real changes (anything but
`unchanged`) found and invented, unchanged units, whether the pipeline compared the same filings
as the key, and whether a real change's evidence is on the page the key cites.
"""

from __future__ import annotations

from ..extract.checks import group_brand
from ..names import same_unit


def _same_names(a: list[str], b: list[str], brand: str = "") -> bool:
    return len(a) == len(b) and all(any(same_unit(x, y, brand) for y in b) for x in a)


def _matches(p: dict, k: dict, brand: str = "") -> bool:
    return (p["kind"] == k["change"] and _same_names(p["from"], k["from"], brand)
            and _same_names(p["to"], k["to"], brand))  # fmt: skip


def score(key: dict, compared: dict) -> dict:
    by_group = {g["group_id"]: g for g in compared["groups"]}
    rows = []
    for g in key["groups"]:
        got = by_group.get(g["group_id"])
        if got is None:
            continue
        key_changes = g["prior_year"]["changes"]
        real_key = [c for c in key_changes if c["change"] != "unchanged"]
        real_got = [c for c in got["changes"] if c["kind"] != "unchanged"]
        b = group_brand(g["group_name"])
        found = [k for k in real_key if any(_matches(p, k, b) for p in real_got)]
        invented = [p for p in real_got if not any(_matches(p, k, b) for k in real_key)]
        unchanged_key = [c for c in key_changes if c["change"] == "unchanged"]
        unchanged_ok = sum(any(_matches(p, k, b) for p in got["changes"]) for k in unchanged_key)
        on_page = sum(
            any(_matches(p, k, b) and any(e["citation"]["page"] == k["page"] for e in p["evidence"]) for p in real_got)
            for k in found
        )
        rows.append({
            "group": g["group_name"],
            "same_filings": got["latest_path"] == g["source"]["path"] and got["prior_path"] == g["prior_year"]["path"],
            "changes_in_key": len(real_key), "found": len(found), "on_key_page": on_page,
            "invented": [(p["kind"], p["from"], p["to"]) for p in invented],
            "missed": [(k["change"], k["from"], k["to"]) for k in real_key if k not in found],
            "unchanged_in_key": len(unchanged_key), "unchanged_found": unchanged_ok,
            "flags": sorted({f for p in got["changes"] for f in p["flags"]} | set(got["flags"])),
        })  # fmt: skip
    summary = {
        "groups": len(rows),
        "groups_exact": sum(
            r["found"] == r["changes_in_key"] and not r["invented"] and r["unchanged_found"] == r["unchanged_in_key"]
            for r in rows
        ),  # fmt: skip
        "same_filings_as_key": sum(r["same_filings"] for r in rows),
        "changes_in_key": sum(r["changes_in_key"] for r in rows),
        "changes_found": sum(r["found"] for r in rows),
        "changes_invented": sum(len(r["invented"]) for r in rows),
        "evidence_on_key_page": sum(r["on_key_page"] for r in rows),
        "unchanged_in_key": sum(r["unchanged_in_key"] for r in rows),
        "unchanged_found": sum(r["unchanged_found"] for r in rows),
    }
    return {"summary": summary, "groups": rows}
