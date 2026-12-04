"""Pure rules for choosing which accounts filings to use. No network access."""

from __future__ import annotations

from datetime import date

# How Companies House labels consolidated accounts (all seen across the 25 groups).
GROUP_DESCRIPTIONS = {
    "accounts-with-accounts-type-group",
    "accounts-with-accounts-type-full-group",
    "accounts-amended-with-accounts-type-group",
    "accounts-amended-with-accounts-type-full-group",
}
FULL_DESCRIPTION = "accounts-with-accounts-type-full"
PRIOR_GAP_DAYS = range(300, 431)  # allows shortened/extended periods and 52/53-week years


def to_row(item: dict) -> dict:
    """Flatten a filing-history item into the fields we keep."""
    return {
        "transaction_id": item.get("transaction_id"),
        "filed_on": item.get("date"),
        "type": item.get("type"),
        "description": item.get("description"),
        "made_up_date": (item.get("description_values") or {}).get("made_up_date"),
        "pages": item.get("pages"),
        "document_metadata": (item.get("links") or {}).get("document_metadata"),
    }


def select_group_accounts(items: list[dict]) -> tuple[list[dict], list[str]]:
    """Latest full-year group accounts and the period before. Returns (filings, flags).

    Interim and initial accounts never match. Where one period was filed more than
    once, the original is kept over an amendment.
    """
    rows = [r for r in map(to_row, items) if r["made_up_date"] and r["document_metadata"]]
    flags: list[str] = []

    candidates = [r for r in rows if r["description"] in GROUP_DESCRIPTIONS]
    if not candidates:
        candidates = [r for r in rows if r["description"] == FULL_DESCRIPTION]
        if candidates:
            flags.append("no_group_accounts_using_full_type")
    if not candidates:
        return [], flags + ["no_full_year_accounts"]

    candidates.sort(key=lambda r: (r["made_up_date"], r["type"] != "AAMD", r["filed_on"]), reverse=True)
    per_period: dict[str, dict] = {}
    for r in candidates:
        per_period.setdefault(r["made_up_date"], r)
    periods = sorted(per_period, reverse=True)[:2]
    selected = [{"role": role, **per_period[p]} for role, p in zip(("latest", "prior"), periods, strict=False)]

    if any(r["type"] == "AAMD" for r in selected):
        flags.append("amended_accounts_selected")
    if len(selected) < 2:
        flags.append("prior_year_missing")
    else:
        gap = (date.fromisoformat(periods[0]) - date.fromisoformat(periods[1])).days
        if gap not in PRIOR_GAP_DAYS:
            flags.append(f"prior_period_gap_{gap}_days")
    return selected, flags
