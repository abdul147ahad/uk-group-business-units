"""Score step E against the answer key, per unit and dimension.

agree       both answer, from the same passage (one quote found in the other, or the same page
            with most words shared)
different   both answer, from different passages: possibly still a fair answer, read to judge
missed      the key answers, we say "not stated"
extra       we answer, the key says "not stated": read to judge (a missed answer in the key, or noise)
both_not    both say "not stated in filing"
"""

from __future__ import annotations

import re
from collections import Counter

from ..enrich.cues import DIMENSIONS, NOT_STATED
from ..evidence.quotes import find_quote
from ..names import same


def _words(s: str) -> set[str]:
    return set(re.findall(r"[a-z]{3,}", s.lower()))


def _same_passage(key: dict, ours: dict) -> bool:
    k, o = key.get("quote") or "", (ours["evidence"] or {}).get("quote", "")
    if not k or not o:
        return False
    if find_quote(k, o).score >= 0.8 or find_quote(o, k).score >= 0.8:
        return True
    shared = len(_words(k) & _words(o)) / max(min(len(_words(k)), len(_words(o))), 1)
    return ours["evidence"]["citation"]["page"] == key.get("page") and shared >= 0.5


def score(key: dict, enriched: dict) -> dict:
    by_group = {g["group_id"]: g for g in enriched["groups"]}
    rows, totals = [], {d: Counter() for d in DIMENSIONS}
    for g in key["groups"]:
        got = by_group.get(g["group_id"])
        if got is None:
            continue
        for ku in g["units"]:
            ou = next((u for u in got["units"] if same(u["name"], ku["name"])), None)
            for dim in DIMENSIONS:
                k = ku["dimensions"][dim]
                o = ou["dimensions"][dim] if ou else {"answer": NOT_STATED, "evidence": None}
                key_says, we_say = k["answer"] != NOT_STATED, o["evidence"] is not None
                if key_says and we_say:
                    outcome = "agree" if _same_passage(k, o) else "different"
                elif key_says:
                    outcome = "missed"
                elif we_say:
                    outcome = "extra"
                else:
                    outcome = "both_not"
                totals[dim][outcome] += 1
                rows.append({"group": g["group_name"], "unit": ku["name"], "dimension": dim, "outcome": outcome,
                             "key": k.get("quote") or k["answer"], "key_page": k.get("page"), "ours": o["answer"],
                             "our_page": (o["evidence"] or {}).get("citation", {}).get("page")})  # fmt: skip
    summary = {d: dict(c) for d, c in totals.items()}
    summary["all"] = dict(sum(totals.values(), Counter()))
    return {"summary": summary, "answers": rows}
