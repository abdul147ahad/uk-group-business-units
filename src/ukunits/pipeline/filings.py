"""Which filer's accounts stand for each group.

Recon fetched the table entity's group accounts and, where its owners include a higher UK
company filing group accounts, that company's too. The group's accounts are those with the
most recent latest year: a parent filing newer group accounts consolidates the table entity
(JCB: J.C.B. Service; Mace: Mace Finance). On a tie, the table entity.
"""

from __future__ import annotations


def group_filings(manifest_docs: list[dict]) -> dict[int, dict]:
    """{group_id: {"source", "latest", "prior", "flags"}} from the manifest's ok documents."""
    by_group: dict[int, dict[str, dict[str, dict]]] = {}
    for d in manifest_docs:
        if d.get("status") == "ok":
            by_group.setdefault(d["group_id"], {}).setdefault(d.get("source", "table_entity"), {})[d["role"]] = d
    out = {}
    for gid, sources in by_group.items():
        usable = {s: docs for s, docs in sources.items() if "latest" in docs}
        if not usable:
            continue
        source = max(usable, key=lambda s: (usable[s]["latest"]["made_up_date"], s == "table_entity"))
        docs = usable[source]
        flags = [f"using_higher_parent:{docs['latest']['filer_company_number']}"] if source != "table_entity" else []
        if "prior" not in docs:
            flags.append("no_prior_year_accounts")
        out[gid] = {"source": source, "latest": docs["latest"], "prior": docs.get("prior"), "flags": flags}
    return out
