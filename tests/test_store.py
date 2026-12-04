"""Step F against a real Postgres (skipped when none is reachable): history and the primary-company rule.

Everything runs inside a transaction that is rolled back, so the database is left as it was.
"""

import pytest

from ukunits import settings

psycopg = pytest.importorskip("psycopg")


@pytest.fixture
def conn():
    try:
        c = psycopg.connect(settings.DATABASE_URL, connect_timeout=2)
    except psycopg.OperationalError:
        pytest.skip("no Postgres reachable (start it with: docker compose up -d db)")
    try:
        yield c
    finally:
        c.rollback()
        c.close()


DOC = {"sha256": "e" * 64, "filer_company_number": "TEST0001", "source": "table_entity", "made_up_date": "2025-12-31",
       "transaction_id": "T1", "format": "scanned_pdf", "pages": 10, "path": "data/raw/TEST0001/x.pdf"}  # fmt: skip


def evidence(page: int, quote: str) -> dict:
    return {"citation": {"page": page, "first_line": 1, "last_line": 1, "source": "primary"}, "quote": quote,
            "page_text_sha1": "f" * 40}  # fmt: skip


def load_one_run(conn, name: str):
    from ukunits.store.loader import Loader, apply_schema

    apply_schema(conn)
    loader = Loader.start_run(conn, "test", "rules", None)
    loader.company("TEST0001", "Test Group plc")
    filing_id = loader.filing(DOC, "TEST0001")
    unit_id = loader.unit("TEST0001", name)
    version_id = loader.version(unit_id, filing_id, {"name": name, "description": "widgets", "basis": "business_line",
                                                     "evidence": [evidence(3, f"{name} makes widgets.")]})  # fmt: skip
    loader.dimensions(version_id, filing_id, {
        "offering": {"answer": "Widgets.", "evidence": evidence(3, "Widgets."), "method": "rules"},
        "customers": {"answer": "not stated in filing", "evidence": None, "method": "rules"},
    })  # fmt: skip
    loader.group_result("TEST0001", filing_id, None, "business_line", None, [])
    return loader.run_id, unit_id


def test_a_second_run_keeps_the_unit_and_its_history(conn):
    run1, unit1 = load_one_run(conn, "Widget Systems")
    run2, unit2 = load_one_run(conn, "Widget Systems")
    assert unit1 == unit2 and run2 > run1  # same identity across runs
    versions = conn.execute("SELECT count(*) FROM bu.unit_version WHERE unit_id = %s", (unit1,)).fetchone()[0]
    current = conn.execute("SELECT run_id FROM bu.current_unit WHERE unit_id = %s", (unit1,)).fetchall()
    assert versions == 2 and current == [(run2,)]  # old version kept, newest one current


def test_units_are_shown_under_the_primary_company_for_the_url(conn):
    _, unit_id = load_one_run(conn, "Widget Systems")
    # the group shares its URL with a larger legal entity: that one is the primary company in search
    conn.execute("UPDATE platform.companies SET url = 'https://widgets.example', employee_count = 100 "
                 "WHERE company_number = 'TEST0001'")  # fmt: skip
    conn.execute("INSERT INTO platform.companies VALUES ('TEST0002', 'Widgets UK Ltd', 'HTTPS://WIDGETS.EXAMPLE', 900)")
    shown = conn.execute("SELECT shown_under_company_number, text_to_embed FROM bu.unit_search_entry "
                         "WHERE unit_id = %s", (unit_id,)).fetchone()  # fmt: skip
    assert shown[0] == "TEST0002"
    assert "offering: Widgets." in shown[1] and "customers" not in shown[1]  # only stated answers are embedded
