"""Step G: the results file. One record per business unit (JSON and CSV), holding what the brief asks for:

- the group and its company number, the top-UK-parent check (decision and why) and each accounts' format;
- the unit's name, short description and basis, and whether the group reports by geography only (flagged);
- the 5 dimensions, each with the page and quote it comes from ("not stated in filing" otherwise);
- the change versus the prior year, with the filing's page and quote where it explains it;
- the source of the unit: filing, page and a short quote.
A group with no units gets one record saying so and why. A unit in the prior year's accounts but not the latest
gets a record too, with change "removed".
"""

from __future__ import annotations

import csv
import json
from pathlib import Path

from ..enrich.cues import DIMENSIONS, NOT_STATED
from ..names import same
from .filings import group_filings

CSV_QUOTE_CHARS = 240
# A unit that left the group is not classified: step E reads the latest accounts, where it no longer appears.
NOT_IN_LATEST = "not classified: the unit is not in the latest accounts"


def _quote(ev: dict | None) -> str:
    return " ".join(ev["quote"].split()) if ev else ""


def _accounts(doc: dict | None) -> dict | None:
    if doc is None:
        return None
    return {"made_up_to": doc["made_up_date"], "format": doc["format"], "transaction_id": doc["transaction_id"]}


def _cited(ev: dict | None, year: str | None = None) -> dict:
    """Page and quote of a piece of evidence (and which accounts, when it can be either)."""
    if ev is None:
        return {**({"filing": None} if year is not None else {}), "page": None, "quote": None}
    return {**({"filing": year} if year is not None else {}), "page": ev["citation"]["page"], "quote": _quote(ev)}


def parent_check(group: dict, recon: dict | None, chosen: dict | None, manifest_docs: list[dict]) -> dict:
    """The brief's first check: is the table entity the UK entity that files the group accounts?"""
    pc = (recon or {}).get("parent_check") or {}
    higher = pc.get("higher_uk_group_filer")
    out = {"table_entity": group["company_number"], "psc_register": pc.get("psc_status"),
           "accounts_filed_by": chosen["latest"]["filer_company_number"] if chosen else None,
           "flags": list((recon or {}).get("flags", []))}  # fmt: skip
    if chosen is None:
        out.update(decision="none", reason="No UK entity's consolidated group accounts were found.")
    elif chosen["source"] == "higher_parent":
        own = [d for d in manifest_docs if d["group_id"] == group["id"] and d.get("source", "table_entity")
               == "table_entity" and d["role"] == "latest" and d.get("status") == "ok"]  # fmt: skip
        own_date = own[0]["made_up_date"] if own else "none"
        out.update(decision="changed", reason=(
            f"{(higher or {}).get('name', 'A higher UK parent')} ({chosen['latest']['filer_company_number']}) owns "
            f"{group['company_number']} and files newer consolidated accounts ({chosen['latest']['made_up_date']} "
            f"vs {own_date}); its accounts are used."))  # fmt: skip
    elif higher:
        above = f"{higher.get('name')} ({higher.get('company_number')})"
        out.update(decision="review", reason=(
            f"{group['company_number']} files group accounts, but {above} above it also files group accounts "
            "and may be the top UK parent."))  # fmt: skip
    else:
        out.update(decision="confirmed", reason=f"{group['company_number']} files the consolidated group accounts.")
    return out


def build(groups: list[dict], manifest_docs: list[dict], recon: dict, extracted: dict, changes: dict,
          enriched: dict, group_ids: set[int] | None = None) -> list[dict]:  # fmt: skip
    filings = group_filings(manifest_docs)
    recon_by = {r["group"]["id"]: r for r in recon.get("groups", [])}
    ext = {d["path"]: d for d in extracted.get("documents", [])}
    chg = {g["group_id"]: g["changes"] for g in changes.get("groups", [])}
    enr = {g["group_id"]: {u["name"]: u["dimensions"] for u in g["units"]} for g in enriched.get("groups", [])}
    records = []
    for g in groups:
        if group_ids is not None and g["id"] not in group_ids:
            continue
        f = filings.get(g["id"])
        parent = parent_check(g, recon_by.get(g["id"]), f, manifest_docs)
        latest = ext.get(f["latest"]["path"]) if f else None
        prior = ext.get(f["prior"]["path"]) if f and f["prior"] else None
        base = {
            "group": {"name": g["name"], "company_number": g["company_number"]},
            "top_uk_parent": {"decision": parent["decision"], "reason": parent["reason"]},
            "accounts": {"latest": _accounts(f["latest"]) if f else None,
                         "prior": _accounts(f["prior"]) if f else None},
            "geography_only": bool(latest and latest["reporting_basis"] == "geography_only"),
        }  # fmt: skip
        if latest is None or not latest["units"]:
            why = (
                "no UK group accounts found"
                if f is None
                else "latest accounts not processed"
                if latest is None
                else "; ".join(x for x in latest["flags"] if not x.startswith("units_from")) or "no units found"
            )
            records.append({**base, "unit": None, "source": None, "dimensions": None, "change_vs_prior": None,
                            "no_units_reason": why})  # fmt: skip
            continue
        group_changes = chg.get(g["id"], [])
        dims = enr.get(g["id"], {})
        for u in latest["units"]:
            c = next((c for c in group_changes if any(same(n, u["name"]) for n in c["to"])), None)
            unit_dims = _dimensions(dims.get(u["name"]))
            # the group as one unit (rule 3) has no description of its own: its cited offering answer stands in
            offering = unit_dims["offering"]
            description = u["description"] or (offering["answer"] if offering["quote"] else "")
            records.append({
                **base, "unit": {"name": u["name"], "description": description, "basis": u["basis"]},
                "source": _cited(u["evidence"][0], "latest"),
                "dimensions": unit_dims,
                "change_vs_prior": _change(c, f, prior is not None),
                "no_units_reason": None,
            })  # fmt: skip
        for c in group_changes:  # units that left: a record each, so removals are visible
            if c["kind"] != "removed":
                continue
            pu = next((u for u in (prior or {}).get("units", []) if same(u["name"], c["from"][0])), None)
            records.append({
                **base, "unit": {"name": c["from"][0], "description": (pu or {}).get("description", ""),
                                 "basis": (pu or {}).get("basis")},
                "source": _cited(pu["evidence"][0] if pu else None, "prior"),
                "dimensions": {dim: {"answer": NOT_IN_LATEST, "page": None, "quote": None} for dim in DIMENSIONS},
                "change_vs_prior": _change(c, f, True),
                "no_units_reason": None,
            })  # fmt: skip
    return records


def _dimensions(dims: dict | None) -> dict:
    """The five answers, each with the page and quote of the latest accounts it comes from."""
    out = {}
    for dim in DIMENSIONS:
        d = (dims or {}).get(dim)
        found = d is not None and d.get("evidence") is not None
        out[dim] = {"answer": d["answer"] if found else NOT_STATED, **_cited(d["evidence"] if found else None)}
    return out


def _change(c: dict | None, f: dict, has_prior: bool) -> dict:
    if not has_prior or c is None:
        why = "no prior-year accounts processed" if not has_prior else "unit not matched in the comparison"
        return {"kind": "not_compared", "from": [], "to": [], "reason": why, **_cited(None, "")}
    ev = c["evidence"][0] if c.get("evidence") else None
    year = "latest" if ev and ev["citation"]["doc_sha256"] == f["latest"]["sha256"] else "prior"
    return {"kind": c["kind"], "from": c["from"], "to": c["to"], **_cited(ev, year if ev else "")}


def change_text(ch: dict, unit_name: str) -> str:
    """The change in words: 'unchanged', 'renamed from X', 'merged from X, Y', 'split from X', 'added', 'removed'."""
    kind, frm = ch.get("kind"), ch.get("from") or []
    if kind == "renamed" or (kind == "unchanged" and frm and frm[0] != unit_name):
        return f"{kind} (last year: {frm[0]})"
    if kind in ("merged", "split"):
        return f"{kind} from {', '.join(frm)}"
    if kind == "not_compared":
        return f"not compared: {ch.get('reason')}"
    return kind or ""


CSV_COLUMNS = [
    "group_name", "company_number", "top_uk_parent", "top_uk_parent_reason",
    "latest_accounts_made_up_to", "latest_accounts_format", "prior_accounts_made_up_to", "prior_accounts_format",
    "unit_name", "unit_description", "unit_basis", "geography_only",
    "source_filing", "source_page", "source_quote",
    *[f"{d}{s}" for d in DIMENSIONS for s in ("", "_page", "_quote")],
    "change_vs_prior", "change_filing", "change_page", "change_quote", "no_units_reason",
]  # fmt: skip


def _short(s: str | None) -> str:
    s = s or ""
    return s if len(s) <= CSV_QUOTE_CHARS else s[: CSV_QUOTE_CHARS - 1].rstrip() + "…"


def to_row(r: dict) -> dict:
    unit, src, ch = r.get("unit") or {}, r.get("source") or {}, r.get("change_vs_prior") or {}
    latest, prior = r["accounts"]["latest"] or {}, r["accounts"]["prior"] or {}
    row = {
        "group_name": r["group"]["name"], "company_number": r["group"]["company_number"],
        "top_uk_parent": r["top_uk_parent"]["decision"], "top_uk_parent_reason": r["top_uk_parent"]["reason"],
        "latest_accounts_made_up_to": latest.get("made_up_to"), "latest_accounts_format": latest.get("format"),
        "prior_accounts_made_up_to": prior.get("made_up_to"), "prior_accounts_format": prior.get("format"),
        "unit_name": unit.get("name"), "unit_description": unit.get("description"), "unit_basis": unit.get("basis"),
        "geography_only": "yes" if r["geography_only"] else "no",
        "source_filing": src.get("filing"), "source_page": src.get("page"),
        "source_quote": _short(src.get("quote")),
        "change_vs_prior": change_text(ch, unit.get("name", "")) if ch else "",
        "change_filing": ch.get("filing"), "change_page": ch.get("page"),
        "change_quote": _short(ch.get("quote")), "no_units_reason": r.get("no_units_reason"),
    }  # fmt: skip
    for d in DIMENSIONS:
        a = (r.get("dimensions") or {}).get(d) or {}
        row[d], row[f"{d}_page"], row[f"{d}_quote"] = a.get("answer"), a.get("page"), _short(a.get("quote"))
    return row


def write(records: list[dict], json_path: Path, csv_path: Path) -> None:
    json_path.parent.mkdir(parents=True, exist_ok=True)
    json_path.write_text(json.dumps({"records": records}, indent=1, ensure_ascii=False) + "\n")
    with csv_path.open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=CSV_COLUMNS)
        w.writeheader()
        for r in records:
            w.writerow(to_row(r))
