"""The results file's records, including the cases the development groups do not produce."""

from ukunits.pipeline.results import CSV_COLUMNS, build, change_text, to_row

GROUP = {"id": 1, "name": "Widgets plc", "company_number": "00000001", "type": "listed"}
SHA_L, SHA_P = "a" * 64, "b" * 64


def doc(role, sha, date, source="table_entity", filer="00000001"):
    return {"group_id": 1, "role": role, "sha256": sha, "made_up_date": date, "status": "ok", "source": source,
            "filer_company_number": filer, "transaction_id": f"T-{role}", "format": "scanned_pdf", "pages": 9,
            "path": f"data/raw/{filer}/{date}.pdf"}  # fmt: skip


def ev(sha, page, quote):
    return {"citation": {"doc_sha256": sha, "page": page, "first_line": 1, "last_line": 1, "source": "primary"},
            "quote": quote, "page_text_sha1": "f" * 40}  # fmt: skip


def unit(name, sha):
    return {"name": name, "description": f"{name} things", "basis": "business_line", "evidence": [ev(sha, 5, name)]}


MANIFEST = [doc("latest", SHA_L, "2025-12-31"), doc("prior", SHA_P, "2024-12-31")]
EXTRACTED = {"documents": [
    {"path": MANIFEST[0]["path"], "reporting_basis": "business_line", "units": [unit("Alpha", SHA_L)], "excluded": [],
     "flags": ["units_from: segment note list"]},
    {"path": MANIFEST[1]["path"], "reporting_basis": "business_line",
     "units": [unit("Alpha", SHA_P), unit("Beta", SHA_P)], "excluded": [], "flags": []},
]}  # fmt: skip
CHANGES = {"groups": [{"group_id": 1, "changes": [
    {"kind": "unchanged", "from": ["Alpha"], "to": ["Alpha"], "evidence": [ev(SHA_P, 5, "Alpha")], "flags": []},
    {"kind": "removed", "from": ["Beta"], "to": [], "evidence": [ev(SHA_L, 7, "Beta was sold in 2025.")], "flags": []},
]}]}  # fmt: skip
ENRICHED = {"groups": [{"group_id": 1, "units": [{"name": "Alpha", "dimensions": {
    "offering": {"answer": "Alpha makes widgets.", "evidence": ev(SHA_L, 5, "Alpha makes widgets."), "method": "rules"},
}}]}]}  # fmt: skip


def test_one_record_per_unit_and_one_for_each_removed_unit():
    records = build([GROUP], MANIFEST, {}, EXTRACTED, CHANGES, ENRICHED)
    alpha, beta = records
    assert alpha["change_vs_prior"]["kind"] == "unchanged" and alpha["source"]["filing"] == "latest"
    assert alpha["dimensions"]["offering"]["page"] == 5 and alpha["dimensions"]["customers"]["answer"] == (
        "not stated in filing"
    )
    assert beta["change_vs_prior"]["kind"] == "removed" and beta["change_vs_prior"]["filing"] == "latest"
    assert beta["change_vs_prior"]["quote"] == "Beta was sold in 2025."
    assert beta["source"]["filing"] == "prior"
    assert alpha["top_uk_parent"]["decision"] == "confirmed"
    assert alpha["accounts"]["latest"] == {"made_up_to": "2025-12-31", "format": "scanned_pdf",
                                           "transaction_id": "T-latest"}  # fmt: skip
    row = to_row(alpha)
    assert list(row) == CSV_COLUMNS or set(row) == set(CSV_COLUMNS)
    assert row["offering"] == "Alpha makes widgets."
    assert row["source_filing"] == "latest" and to_row(beta)["source_filing"] == "prior"
    assert to_row(beta)["change_vs_prior"] == "removed" and row["geography_only"] == "no"


def test_a_group_without_units_gets_one_record_saying_why():
    empty = {"documents": [{"path": MANIFEST[0]["path"], "reporting_basis": "none_found", "units": [], "excluded": [],
                            "flags": ["no_units_found"]}]}  # fmt: skip
    (record,) = build([GROUP], MANIFEST, {}, empty, {}, {})
    assert record["unit"] is None and "no_units_found" in record["no_units_reason"]
    assert set(to_row(record)) == set(CSV_COLUMNS)
    (no_accounts,) = build([GROUP], [], {}, {}, {}, {})
    assert no_accounts["no_units_reason"] == "no UK group accounts found"
    assert no_accounts["top_uk_parent"]["decision"] == "none"


def test_a_higher_parent_that_was_not_used_is_flagged_for_review():
    recon = {
        "groups": [
            {
                "group": {"id": 1},
                "flags": ["possible_higher_uk_parent:00000009"],
                "parent_check": {
                    "psc_status": "ok",
                    "higher_uk_group_filer": {"company_number": "00000009", "name": "WIDGETS HOLDINGS"},
                },
            }
        ]
    }
    (record, _) = build([GROUP], MANIFEST, recon, EXTRACTED, CHANGES, ENRICHED)
    assert record["top_uk_parent"]["decision"] == "review" and "WIDGETS HOLDINGS" in record["top_uk_parent"]["reason"]


def test_changes_in_words():
    assert change_text({"kind": "renamed", "from": ["Nutrition"]}, "Foods") == "renamed (last year: Nutrition)"
    assert change_text({"kind": "unchanged", "from": ["Foods"]}, "Foods") == "unchanged"
    assert change_text({"kind": "merged", "from": ["A", "B"]}, "C") == "merged from A, B"
    assert change_text({"kind": "not_compared", "reason": "no prior-year accounts processed"}, "A") == (
        "not compared: no prior-year accounts processed"
    )
