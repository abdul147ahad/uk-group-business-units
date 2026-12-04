"""Step F: load one pipeline run into Postgres (sql/schema.sql), adding to what is there.

Nothing is updated in place or deleted: a run adds a pipeline_run row, versions of units, and
their evidence. A unit keeps its identity across filings and runs through its aliases (normalised
names it has been known by): step D's 'unchanged' and 'renamed' carry the identity from the prior
year to the latest; 'added', 'split' and 'merged' create new units, with the lineage kept in
bu.unit_change. The platform's companies table is only read, except that a stand-in row is added
for a group the table does not yet hold (the stand-in exists only when running on its own).
"""

from __future__ import annotations

from pathlib import Path

import psycopg

from ..names import norm

SCHEMA = Path(__file__).resolve().parents[3] / "sql" / "schema.sql"


def apply_schema(conn: psycopg.Connection) -> None:
    conn.execute(SCHEMA.read_text())


class Loader:
    def __init__(self, conn: psycopg.Connection, run_id: int):
        self.conn, self.run_id = conn, run_id
        self._filing: dict[str, int] = {}

    @classmethod
    def start_run(cls, conn: psycopg.Connection, code_version: str, extractor: str, llm_model: str | None) -> Loader:
        run_id = conn.execute(
            "INSERT INTO bu.pipeline_run (code_version, extractor, llm_model) VALUES (%s, %s, %s) RETURNING run_id",
            (code_version, extractor, llm_model),
        ).fetchone()[0]
        return cls(conn, run_id)

    def company(self, number: str, name: str) -> None:
        self.conn.execute(
            "INSERT INTO platform.companies (company_number, name) VALUES (%s, %s) ON CONFLICT DO NOTHING",
            (number, name),
        )

    def filing(self, doc: dict, group_number: str) -> int:
        sha = doc["sha256"]
        if sha not in self._filing:
            self._filing[sha] = self.conn.execute(
                """INSERT INTO bu.filing (doc_sha256, group_company_number, filer_company_number, source,
                       made_up_date, transaction_id, format, pages, path)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                   ON CONFLICT (doc_sha256) DO UPDATE SET doc_sha256 = EXCLUDED.doc_sha256
                   RETURNING filing_id""",
                (sha, group_number, doc["filer_company_number"], doc.get("source", "table_entity"),
                 doc["made_up_date"], doc["transaction_id"], doc["format"], doc.get("pages"), doc["path"]),
            ).fetchone()[0]  # fmt: skip
        return self._filing[sha]

    def evidence(self, ev: dict, filing_id: int) -> int:
        c = ev["citation"]
        return self.conn.execute(
            """INSERT INTO bu.evidence (filing_id, page, first_line, last_line, reading, quote, page_text_sha1)
               VALUES (%s, %s, %s, %s, %s, %s, %s)
               ON CONFLICT (filing_id, page, first_line, last_line, reading, page_text_sha1)
               DO UPDATE SET quote = bu.evidence.quote
               RETURNING evidence_id""",
            (filing_id, c["page"], c["first_line"], c["last_line"], c.get("source", "primary"), ev["quote"],
             ev["page_text_sha1"]),
        ).fetchone()[0]  # fmt: skip

    def unit(self, group_number: str, name: str, *, create: bool = True) -> str | None:
        """The unit known in this group by `name` (any alias), created if new."""
        row = self.conn.execute(
            "SELECT unit_id FROM bu.unit_alias WHERE group_company_number = %s AND alias_key = %s",
            (group_number, norm(name)),
        ).fetchone()
        if row or not create:
            return row[0] if row else None
        unit_id = self.conn.execute(
            "INSERT INTO bu.business_unit (group_company_number, created_run_id) VALUES (%s, %s) RETURNING unit_id",
            (group_number, self.run_id),
        ).fetchone()[0]
        self.alias(group_number, name, unit_id)
        return unit_id

    def alias(self, group_number: str, name: str, unit_id: str) -> None:
        self.conn.execute(
            "INSERT INTO bu.unit_alias (group_company_number, alias_key, unit_id) VALUES (%s, %s, %s) "
            "ON CONFLICT DO NOTHING",
            (group_number, norm(name), unit_id),
        )

    def version(self, unit_id: str, filing_id: int, unit: dict) -> int:
        version_id = self.conn.execute(
            """INSERT INTO bu.unit_version (unit_id, filing_id, run_id, name, description, basis)
               VALUES (%s, %s, %s, %s, %s, %s) RETURNING version_id""",
            (unit_id, filing_id, self.run_id, unit["name"], unit.get("description", ""), unit["basis"]),
        ).fetchone()[0]
        for ev in unit["evidence"]:
            self.conn.execute(
                "INSERT INTO bu.unit_version_evidence VALUES (%s, %s) ON CONFLICT DO NOTHING",
                (version_id, self.evidence(ev, filing_id)),
            )
        return version_id

    def dimensions(self, version_id: int, filing_id: int, dims: dict) -> None:
        for dim, d in dims.items():
            evidence_id = self.evidence(d["evidence"], filing_id) if d.get("evidence") else None
            self.conn.execute(
                "INSERT INTO bu.unit_dimension (version_id, dimension, answer, evidence_id, method) "
                "VALUES (%s, %s, %s, %s, %s)",
                (version_id, dim, d["answer"], evidence_id, d.get("method", "rules")),
            )

    def excluded(self, filing_id: int, items: list[dict]) -> None:
        for x in items:
            evidence_id = self.evidence(x["evidence"][0], filing_id) if x.get("evidence") else None
            self.conn.execute(
                "INSERT INTO bu.excluded_item (run_id, filing_id, name, reason, evidence_id) "
                "VALUES (%s, %s, %s, %s, %s)",
                (self.run_id, filing_id, x["name"], x["reason"], evidence_id),
            )

    def group_result(self, group_number: str, latest_id: int | None, prior_id: int | None, basis: str,
                     reason: str | None, flags: list[str]) -> None:  # fmt: skip
        self.conn.execute(
            """INSERT INTO bu.group_result (run_id, group_company_number, latest_filing_id, prior_filing_id,
                   reporting_basis, no_units_reason, flags) VALUES (%s, %s, %s, %s, %s, %s, %s)""",
            (self.run_id, group_number, latest_id, prior_id, basis, reason, flags),
        )

    def change(self, group_number: str, prior_id: int, latest_id: int, c: dict, from_ids: list, to_ids: list) -> None:
        filing_of = {"latest": latest_id, "prior": prior_id}
        evidence_id = None
        for ev in c.get("evidence", []):  # the explanation may be in either year's filing
            sha = ev["citation"]["doc_sha256"]
            fid = next((f for s, f in self._filing.items() if s == sha), filing_of["latest"])
            evidence_id = self.evidence(ev, fid)
            break
        self.conn.execute(
            """INSERT INTO bu.unit_change (run_id, group_company_number, prior_filing_id, latest_filing_id, kind,
                   from_unit_ids, to_unit_ids, evidence_id, flags) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)""",
            (self.run_id, group_number, prior_id, latest_id, c["kind"], from_ids, to_ids, evidence_id, c["flags"]),
        )
