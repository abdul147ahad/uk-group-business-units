"""The rules extractor on small made-up filings, one per way groups name their parts."""

import pytest

from ukunits.domain.documents import DocumentText, PageText
from ukunits.evidence.resolver import Resolver
from ukunits.extract.finalise import finalise
from ukunits.extract.rules.extractor import RulesExtractor, is_geography, short_name
from ukunits.extract.rules.finders import _split_list
from ukunits.locate.locator import LocatedDocument, LocatedPage
from ukunits.names import same

SHA = "c" * 64
FILLER = "The Group continued to invest in its people and operations during the year."


def run(pages: dict[int, tuple[str, str]], group="Example Group plc"):
    """pages: {page: (role, text)}. Returns the finalised extraction (citations resolved)."""
    doc = DocumentText(
        doc_sha256=SHA,
        filer_company_number="00000001",
        source_path="data/raw/x.pdf",
        made_up_date="2025-12-31",
        role="latest",
        pages={n: PageText(page=n, text=t, method="ocr") for n, (_, t) in pages.items()},
    )
    located = LocatedDocument(doc_sha256=SHA, pages=[
        LocatedPage(page=n, role=role, score=12.0, rank=1, selected=True, reasons=["heading: test (+10)"])
        for n, (role, _) in pages.items()
    ])  # fmt: skip
    draft = RulesExtractor().extract(doc, located, group)
    return finalise(draft, Resolver(lambda sha: doc))


def names(result):
    return [u.name for u in result.units]


def test_segment_list_with_count_and_a_central_item_set_aside():
    result = run(
        {
            90: (
                "segment_note",
                "3. Segment information\nThe Group has three reportable segments: Alpha Systems,\n"
                "Beta Services, and Corporate.\nAlpha Systems 1,200 1,100\nBeta Services 800 750\n",
            )
        }
    )
    assert names(result) == ["Alpha Systems", "Beta Services"]
    assert [x.name for x in result.excluded] == ["Corporate"]
    assert result.reporting_basis == "business_line"
    assert all(u.evidence and u.name in u.evidence[0].quote for u in result.units)  # cut from our text


def test_regional_segments_are_replaced_by_the_businesses_described():
    result = run({
        3: ("business_description", "At a glance\nAlpha is a leading maker of widgets for industry.\n"
            "Beta is the largest provider of widget servicing.\nGamma is a specialist in widget finance.\n"),
        90: ("segment_note", "2 Segmental analysis\nThe Board monitors its two geographical segments, North America\n"
             "and International, to assess performance.\n"),
    })  # fmt: skip
    assert names(result) == ["Alpha", "Beta", "Gamma"]
    assert result.reporting_basis == "geography_only"
    assert {x.name for x in result.excluded} == {"North America", "International"}
    assert any("geography_only" in f for f in result.flags)


def test_single_class_of_business_gives_one_unit_named_after_the_group():
    result = run(
        {
            29: (
                "segment_note",
                "5. Turnover\nThe group companies are engaged in a single class of business:\n"
                "the design and manufacture of excavators.\nEurope 1,000\nAsia 500\n",
            )
        },
        group="J.C. Bamford Excavators Limited (JCB)",
    )
    assert names(result) == ["JCB"] and result.reporting_basis == "single_business"
    assert "single class of business" in result.units[0].evidence[0].quote


def test_a_part_that_was_demerged_is_excluded_not_a_unit():
    result = run(
        {
            119: (
                "segment_note",
                "4. Divisional analysis\nIn 2024 the Group had two Engines for growth (Consult "
                "and Construct).\nFollowing the de-merger of the Consult engine, the Group has one engine.\n",
            )
        }
    )
    assert names(result) == ["Construct"]
    assert [x.name for x in result.excluded] == ["Consult"]


@pytest.mark.parametrize("text,count,expected", [
    ("Beauty & Wellbeing, Personal Care, Home Care and Foods", 4, ["Beauty & Wellbeing", "Personal Care", "Home Care",
                                                                   "Foods"]),
    ("Integrated Gas, Upstream, Chemicals and Products, and Corporate", None, ["Integrated Gas", "Upstream",
                                                                              "Chemicals and Products", "Corporate"]),
    ("Bupa Asia Pacific; Europe and Latin America; and Bupa Global, India and UK", 3,
     ["Bupa Asia Pacific", "Europe and Latin America", "Bupa Global, India and UK"]),
    ("Greene King pubs; Destination Brands, Ventures, Pub Partners; and Brewing & Brands", 5,
     ["Greene King pubs", "Destination Brands", "Ventures", "Pub Partners", "Brewing & Brands"]),
])  # fmt: skip
def test_lists_split_into_names(text, count, expected):
    assert _split_list(text, count) == expected


def test_name_matching_allows_ocr_slips_but_not_different_names():
    assert same("Civit Aerospace", "Civil Aerospace")
    assert same("Aged care", "Aged care services")
    assert same("Beauty and Wellbeing", "Beauty & Wellbeing")
    assert not same("Swire", "Swire Properties")


def test_regions_and_names_that_only_look_like_regions():
    assert is_geography("Rest of World", "Compass")
    assert is_geography("Bupa Global, India and UK", "Bupa")
    assert not is_geography("New Markets", "Rolls-Royce")
    assert not is_geography("Business & Industry", "Compass")


def test_short_name():
    assert short_name("J.C. Bamford Excavators Limited (JCB)") == "JCB"
    assert short_name("Arup Group Limited") == "Arup"


def test_chart_legends_and_text_box_grids_are_not_parts():
    from ukunits.extract.rules.finders import PageView, definitions, tables

    legend = PageView.build(5, "layout", "business_description", "Transport - 31%\nCombat - 30%\nMarine - 10%")
    assert definitions(legend) == []  # a share of revenue, not a definition
    defined = PageView.build(5, "layout", "business_description", "Marine - engines for ships and boats")
    assert [c.name for c in definitions(defined)] == ["Marine"]

    grid = "| Buybacks | Upstream cash capex [B] |\n|---|---|\n| 13 consecutive quarters | ~$12-14 billion |"
    view = PageView.build(9, "layout", "segment_note", "Buybacks Upstream cash capex", grid)
    assert tables(view) == []  # text boxes laid out as a grid
    seg = "| | Integrated Gas | Upstream |\n|---|---|---|\n| Revenue | 1,200 | 3,400 |"
    view = PageView.build(9, "layout", "segment_note", "Integrated Gas Upstream Revenue", seg)
    assert {c.name for c in tables(view)} >= {"Integrated Gas", "Upstream"}
