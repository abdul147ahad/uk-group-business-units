"""Step D on small made-up filings: one test per kind of change, and the choice of filer."""

from ukunits.compare.changes import compare
from ukunits.domain.documents import DocumentText, PageText
from ukunits.domain.evidence import Citation
from ukunits.domain.units import BusinessUnit
from ukunits.evidence.resolver import Resolver
from ukunits.pipeline.filings import group_filings

LATEST, PRIOR = "a" * 64, "b" * 64


def doc(sha: str, pages: dict[int, str]) -> DocumentText:
    return DocumentText(doc_sha256=sha, filer_company_number="1", source_path=f"{sha[:3]}.pdf",
                        made_up_date="2025-12-31", role="latest" if sha == LATEST else "prior",
                        pages={n: PageText(page=n, text=t, method="ocr") for n, t in pages.items()})  # fmt: skip


def units(d: DocumentText, names: list[str], page: int = 1) -> list[BusinessUnit]:
    """Units cited on the line of `page` that names them."""
    resolver = Resolver(lambda sha: d)
    lines = [ln for ln in d.pages[page].text.splitlines() if ln.strip()]
    out = []
    for name in names:
        n = next(i + 1 for i, ln in enumerate(lines) if name in ln)
        ev = resolver.resolve(Citation(doc_sha256=d.doc_sha256, page=page, first_line=n, last_line=n))
        out.append(BusinessUnit(name=name, description="", basis="business_line", evidence=[ev]))
    return out


def run(latest_pages, latest_names, prior_pages, prior_names):
    ld, pd = doc(LATEST, latest_pages), doc(PRIOR, prior_pages)
    return compare(units(ld, latest_names), units(pd, prior_names), ld, pd)


def kinds(changes):
    return sorted((c.kind, tuple(c.from_), tuple(c.to)) for c in changes)


def test_same_units_are_unchanged_even_when_spelled_differently():
    changes = run({1: "Personal Care\nHome Care"}, ["Personal Care", "Home Care"],
                  {1: "Personat Care\nHome Care"}, ["Personat Care", "Home Care"])  # fmt: skip
    assert kinds(changes) == [("unchanged", ("Home Care",), ("Home Care",)),
                              ("unchanged", ("Personat Care",), ("Personal Care",))]  # fmt: skip
    assert "name_spelled_differently" in next(c for c in changes if c.from_ == ["Personat Care"]).flags


def test_removed_unit_is_explained_by_the_filing():
    latest = {1: "Foods\nHome Care", 2: "The demerger of our Ice Cream business completed in December 2025."}
    changes = run(
        latest, ["Foods", "Home Care"], {1: "Foods\nHome Care\nIce Cream"}, ["Foods", "Home Care", "Ice Cream"]
    )
    removed = next(c for c in changes if c.kind == "removed")
    assert removed.from_ == ["Ice Cream"] and removed.citations[0].page == 2 and not removed.flags


def test_split_into_two_new_units():
    latest = {
        1: "Ventures\nPub Partners\nBrewing",
        2: "Partnerships & Ventures was no longer a standalone division: it became Ventures and Pub Partners.",
    }
    changes = run(latest, ["Ventures", "Pub Partners", "Brewing"],
                  {1: "Partnerships & Ventures\nBrewing"}, ["Partnerships & Ventures", "Brewing"])  # fmt: skip
    assert ("split", ("Partnerships & Ventures",), ("Ventures", "Pub Partners")) in kinds(changes)


def test_merged_into_one_new_unit():
    latest = {1: "Retail", 2: "During the year Food Retail and Clothing Retail were combined to form Retail."}
    changes = run(latest, ["Retail"], {1: "Food Retail\nClothing Retail"}, ["Food Retail", "Clothing Retail"])
    assert kinds(changes) == [("merged", ("Food Retail", "Clothing Retail"), ("Retail",))]


def test_rename_needs_the_filings_words():
    latest = {1: "Foods", 2: "Foods (previously reported as Nutrition) is unchanged in scope."}
    assert kinds(run(latest, ["Foods"], {1: "Nutrition"}, ["Nutrition"])) == [("renamed", ("Nutrition",), ("Foods",))]

    silent = run({1: "Foods"}, ["Foods"], {1: "Nutrition"}, ["Nutrition"])  # nothing says why
    assert kinds(silent) == [("added", (), ("Foods",)), ("removed", ("Nutrition",), ())]
    assert all({"no_explanation_found", "possible_rename"} <= set(c.flags) for c in silent)


def test_the_filer_with_the_newest_group_accounts_stands_for_the_group():
    def d(source, role, date, filer):
        return {"group_id": 1, "source": source, "role": role, "made_up_date": date, "filer_company_number": filer,
                "status": "ok", "path": f"{filer}-{date}.pdf"}  # fmt: skip

    table = [d("table_entity", "latest", "2024-12-31", "A"), d("table_entity", "prior", "2023-12-31", "A")]
    parent = [d("higher_parent", "latest", "2025-12-31", "P"), d("higher_parent", "prior", "2024-12-31", "P")]
    chosen = group_filings(table + parent)[1]
    assert chosen["source"] == "higher_parent" and chosen["latest"]["filer_company_number"] == "P"
    assert chosen["flags"] == ["using_higher_parent:P"]
    tie = [d("higher_parent", "latest", "2024-12-31", "P"), d("higher_parent", "prior", "2023-12-31", "P")]
    assert group_filings(table + tie)[1]["source"] == "table_entity"


def test_same_unit_with_words_added_is_unchanged():
    changes = run({1: "Bus\nRail"}, ["Bus", "Rail"], {1: "Bus operations\nRail operations"},
                  ["Bus operations", "Rail operations"])  # fmt: skip
    assert [k[0] for k in kinds(changes)] == ["unchanged", "unchanged"]
