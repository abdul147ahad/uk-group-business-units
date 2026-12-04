"""The audit finds every quote on its page and every unit name in its quote, and reports what is not."""

from ukunits.pipeline.audit import audit

PAGES = {("T1", 5): ["Segment information\nThe group has two divisions:\nRail and Highways."],
         ("T1", 9): ["Rail builds and maintains track for Network Rail.", "(layout reading)"]}  # fmt: skip


def page_texts(transaction_id: str, page: int) -> list[str]:
    return PAGES.get((transaction_id, page), [])


def record(name: str, quote: str, page: int = 5, dims: dict | None = None, group: str = "Acme Group plc") -> dict:
    return {"group": {"name": group, "company_number": "00000001"},
            "accounts": {"latest": {"transaction_id": "T1"}, "prior": None},
            "unit": {"name": name}, "source": {"filing": "latest", "page": page, "quote": quote},
            "dimensions": dims,
            "change_vs_prior": {"kind": "unchanged", "filing": None, "page": None, "quote": None}}  # fmt: skip


def test_quotes_and_names_from_the_filing_pass():
    dims = {"offering": {"answer": "track", "page": 9, "quote": "Rail builds and maintains  track"}}
    out = audit([record("Rail", "The group has two divisions: Rail and Highways.", dims=dims),
                 record("Highways", "Rail and Highways.")], page_texts)  # fmt: skip
    assert out["failures"] == []
    assert out["quotes"] == {"unit": [2, 2], "dimension": [1, 1], "change": [0, 0]}


def test_a_quote_not_on_its_page_is_reported():
    out = audit([record("Rail", "The group has three divisions: Rail, Highways and Property.")], page_texts)
    assert out["quotes"]["unit"] == [1, 0]
    assert any("not on page 5" in f for f in out["failures"])


def test_a_unit_name_not_in_its_quote_is_reported():
    out = audit([record("Property", "The group has two divisions:")], page_texts)
    assert any("unit name not in its own quote" in f for f in out["failures"])


def test_a_groups_only_unit_may_be_named_after_the_group():
    out = audit([record("Acme", "The group has two divisions:")], page_texts)
    assert out["failures"] == []
    assert out["names"] == {"named after the group (rule 4)": 1}
    other = audit([record("Widgets", "The group has two divisions:")], page_texts)  # not the group's name
    assert any("unit name not in its own quote" in f for f in other["failures"])
