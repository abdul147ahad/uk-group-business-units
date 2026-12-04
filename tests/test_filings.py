from ukunits.companies_house.filings import select_group_accounts


def item(made_up, desc="accounts-with-accounts-type-group", type_="AA", filed=None, tx=None):
    return {
        "transaction_id": tx or f"tx-{made_up}-{type_}",
        "date": filed or made_up,
        "type": type_,
        "description": desc,
        "description_values": {"made_up_date": made_up},
        "pages": 100,
        "links": {"document_metadata": f"https://doc/{made_up}"},
    }


def test_picks_latest_and_prior_and_skips_interim():
    items = [
        item("2025-12-31"),
        item("2025-06-30", desc="accounts-with-accounts-type-interim"),
        item("2024-12-31"),
        item("2023-12-31"),
    ]
    selected, flags = select_group_accounts(items)
    assert [(s["role"], s["made_up_date"]) for s in selected] == [("latest", "2025-12-31"), ("prior", "2024-12-31")]
    assert flags == []


def test_full_group_label_counts_as_group():
    selected, _ = select_group_accounts([item("2025-12-31", desc="accounts-with-accounts-type-full-group")])
    assert selected[0]["made_up_date"] == "2025-12-31"


def test_original_preferred_over_amendment_for_same_period():
    items = [
        item("2025-12-31", desc="accounts-amended-with-accounts-type-group", type_="AAMD", filed="2026-06-01"),
        item("2025-12-31", filed="2026-04-01"),
        item("2024-12-31"),
    ]
    selected, flags = select_group_accounts(items)
    assert selected[0]["type"] == "AA"
    assert "amended_accounts_selected" not in flags


def test_flags_missing_prior_and_odd_gap():
    _, flags = select_group_accounts([item("2025-12-31")])
    assert "prior_year_missing" in flags
    _, flags = select_group_accounts([item("2025-12-31"), item("2023-12-31")])
    assert any(f.startswith("prior_period_gap_") for f in flags)


def test_falls_back_to_full_accounts_with_flag():
    selected, flags = select_group_accounts([item("2025-12-31", desc="accounts-with-accounts-type-full")])
    assert selected and "no_group_accounts_using_full_type" in flags
