"""Top-UK-parent check: walk up UK-registered corporate owners (PSC register).

If an owner further up also files group accounts, the entity we were given may not
be the top UK parent. Parsing is pure; only `walk_up` touches the network.
"""

from __future__ import annotations

import re
from difflib import SequenceMatcher
from typing import Protocol


class Registry(Protocol):
    """The two lookups the walk needs; CompaniesHouse satisfies it, so can a test fake."""

    def company(self, number: str) -> dict | None: ...
    def psc(self, number: str) -> dict | None: ...


UK_MARKERS = ("england", "wales", "scotland", "united kingdom", "northern ireland", "companies house", "great britain")


def normalise_company_number(raw: str | None) -> str | None:
    """'SC 36386' -> 'SC036386', '564955' -> '00564955'. None if not a UK number."""
    if not raw:
        return None
    m = re.fullmatch(r"(SC|NI|OC|SO|NC|R)?(\d{1,8})", re.sub(r"[\s.\-]", "", raw).upper())
    if not m:
        return None
    prefix = m.group(1) or ""
    return prefix + m.group(2).zfill(8 - len(prefix))


def corporate_owners(psc_payload: dict) -> list[dict]:
    """Active corporate owners from a PSC register payload."""
    owners = []
    for it in psc_payload.get("items", []):
        if it.get("ceased_on") or "corporate-entity" not in (it.get("kind") or ""):
            continue
        ident = it.get("identification") or {}
        where = " ".join(str(ident.get(k, "")) for k in ("country_registered", "place_registered", "legal_authority"))
        owners.append(
            {
                "name": it.get("name"),
                "uk_registered": any(m in where.lower() for m in UK_MARKERS),
                "company_number": normalise_company_number(ident.get("registration_number")),
                "majority": any("75-to-100" in n for n in it.get("natures_of_control", [])),
            }
        )
    return owners


_FORM = re.compile(r"\b(?:limited|ltd|plc|p l c|public limited company|company|co|llp|the|and|of)\b")


def same_company(a: str, b: str) -> bool:
    """Two spellings of one company name ('Cf Cooper Acquisitions Limited' / 'CF COOPER ACQUISITIONS LTD')."""
    x, y = (" ".join(_FORM.sub(" ", re.sub(r"[^a-z0-9]+", " ", n.lower().replace("&", " and "))).split())
            for n in (a, b))  # fmt: skip
    return bool(x) and (x == y or SequenceMatcher(None, x, y).ratio() >= 0.85)


def walk_up(ch: Registry, number: str, max_depth: int = 5) -> dict:
    """Follow UK corporate owners upwards and report the highest one filing group accounts."""
    chain: list[dict] = []
    psc_status = None
    current, seen = number, {number}
    for _ in range(max_depth):
        payload = ch.psc(current)
        if psc_status is None:
            psc_status = "not_available" if payload is None else ("ok" if payload.get("items") else "empty")
        owners = corporate_owners(payload or {})
        uk = sorted((o for o in owners if o["uk_registered"] and o["company_number"]), key=lambda o: not o["majority"])
        if not uk:
            foreign = [o["name"] for o in owners if not o["uk_registered"]]
            if foreign:
                chain.append({"stops_at": current, "non_uk_owners": foreign})
            break
        parent = uk[0]["company_number"]
        if parent in seen:
            break
        seen.add(parent)
        profile = ch.company(parent) or {}
        registered = profile.get("company_name") or ""
        if registered and uk[0]["name"] and not same_company(uk[0]["name"], registered):
            # the register names one owner but gives another company's number (a filing error; seen
            # for Punch Pubs: 'CF Cooper Acquisitions Limited' with Argenta Holdco's number). Stop, and say so.
            chain.append(
                {
                    "stops_at": current,
                    "psc_number_name_mismatch": {
                        "psc_name": uk[0]["name"],
                        "registration_number": parent,
                        "registered_name": registered,
                    },
                }
            )
            break
        last = (profile.get("accounts") or {}).get("last_accounts") or {}
        chain.append(
            {
                "company_number": parent,
                "name": profile.get("company_name") or uk[0]["name"],
                "status": profile.get("company_status"),
                "last_accounts_type": last.get("type"),
                "last_accounts_made_up_to": last.get("made_up_to"),
            }
        )
        current = parent

    group_filers = [c for c in chain if c.get("last_accounts_type") == "group" and c.get("status") == "active"]
    return {
        "psc_status": psc_status,
        "ownership_chain": chain,
        "higher_uk_group_filer": group_filers[-1] if group_filers else None,
    }
