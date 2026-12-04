"""Phase 0: scan Companies House per group before downloading anything.

Records the registered profile, the accounts filing types seen, the two filings to
use, and the top-UK-parent check. Where a higher UK entity also files group accounts,
its filings are selected too, so both can be read before deciding the source.
"""

from __future__ import annotations

import logging
from collections import Counter
from datetime import UTC, datetime

from ..companies_house.client import CompaniesHouse
from ..companies_house.filings import select_group_accounts
from ..companies_house.ownership import walk_up

log = logging.getLogger(__name__)


def recon_group(ch: CompaniesHouse, group: dict) -> dict:
    number = group["company_number"]
    rec: dict = {"group": group, "flags": []}
    profile = ch.company(number)
    if profile is None:
        rec["flags"].append("company_not_found")
        return rec

    accounts = profile.get("accounts") or {}
    last = accounts.get("last_accounts") or {}
    rec["profile"] = {
        "registered_name": profile.get("company_name"),
        "status": profile.get("company_status"),
        "company_type": profile.get("type"),
        "jurisdiction": profile.get("jurisdiction"),
        "sic_codes": profile.get("sic_codes", []),
        "last_accounts": last,
        "next_accounts_due": accounts.get("next_due"),
        "accounts_overdue": accounts.get("overdue"),
    }
    if profile.get("company_status") != "active":
        rec["flags"].append(f"status_{profile.get('company_status')}")
    if accounts.get("overdue"):
        rec["flags"].append("accounts_overdue")

    items = ch.filing_history(number)
    rec["accounts_filing_types_seen"] = dict(Counter(i.get("description") or "?" for i in items))
    selected, flags = select_group_accounts(items)
    rec["selected_filings"] = selected
    rec["flags"] += flags
    # Newest accounts are not group accounts: the entity may have stopped consolidating.
    if selected and last.get("made_up_to", "") > selected[0]["made_up_date"]:
        rec["flags"].append(f"newer_non_group_accounts:{last['made_up_to']}:{last.get('type')}")

    rec["parent_check"] = walk_up(ch, number)
    higher = rec["parent_check"]["higher_uk_group_filer"]
    if higher:
        rec["flags"].append(f"possible_higher_uk_parent:{higher['company_number']}")
        h_selected, h_flags = select_group_accounts(ch.filing_history(higher["company_number"]))
        rec["higher_parent_filings"] = {**higher, "selected_filings": h_selected, "flags": h_flags}
    return rec


def run(ch: CompaniesHouse, groups: list[dict]) -> dict:
    results = []
    for g in groups:
        rec = recon_group(ch, g)
        results.append(rec)
        picked = " | ".join(f"{s['role']} {s['made_up_date']} {s['pages']}p" for s in rec.get("selected_filings", []))
        flags = f"  FLAGS: {', '.join(rec['flags'])}" if rec["flags"] else ""
        log.info("%2d %-9s %-38s %s%s", g["id"], g["company_number"], g["name"][:38], picked, flags)
    return {
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "api_calls": ch.api_calls,
        "groups": results,
    }
