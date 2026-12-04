"""Code checks on units: more region forms ("APAC & EEME", "Overseas"), residual lines ("Rest of Group"), and
convention C1 (revenue by type of sale is one business, named after the group)."""

from ukunits.domain.evidence import Citation, Evidence
from ukunits.domain.units import BusinessUnit, UnitExtraction
from ukunits.extract.checks import check, is_sale_type
from ukunits.extract.places import is_region
from ukunits.extract.rules.extractor import is_non_unit


def test_more_region_forms():
    for name in ["APAC & EEME", "Overseas", "International", "CEEMEA"]:
        assert is_region(name), name
    for name in ["UK Bakery", "International Distribution", "Global Solutions"]:
        assert not is_region(name), name


def test_rest_of_group_is_a_residual_line():
    assert is_non_unit("Rest of Group")
    assert is_non_unit("Rest of the Group")
    assert not is_non_unit("Restaurants")


def test_sale_types():
    for name in ["Vehicle sales", "Aftersales", "After-sales", "Contract hire and rental", "Services",
                 "New motor vehicles", "Used motor vehicles", "Vehicle rental"]:  # fmt: skip
        assert is_sale_type(name), name
    for name in ["Building Services", "Rail", "Retail", "Electricals", "Personal Care", "New Homes", "Motor Finance"]:
        assert not is_sale_type(name), name


def _unit(name: str, line: str) -> BusinessUnit:
    cite = Citation(doc_sha256="0" * 64, page=38, first_line=1, last_line=1)
    return BusinessUnit(name=name, description=f"{name} revenue", basis="product",
                        evidence=[Evidence(citation=cite, quote=line, char_start=0, char_end=len(line),
                                           page_text_sha1="0" * 40)])  # fmt: skip


def test_revenue_types_become_one_unit_named_after_the_group():
    units = [_unit("Vehicle sales", "Vehicle sales 1,167.1"), _unit("Aftersales", "Aftersales 113.4"),
             _unit("Contract hire and rental", "Contract hire and rental 46.0")]  # fmt: skip
    out = check(UnitExtraction(doc_sha256="0" * 64, extractor="test", reporting_basis="business_line", units=units),
                "JCT600 LIMITED")  # fmt: skip
    assert [u.name.lower() for u in out.units] == ["jct600"]  # the brand, from the registered name
    assert out.reporting_basis == "single_business"
    assert len(out.units[0].evidence) == 3
    assert any(f.startswith("revenue_types_are_one_business") for f in out.flags)


def test_real_units_are_left_alone():
    units = [_unit("Air", "Air 2,000"), _unit("Rail", "Rail 900")]
    out = check(UnitExtraction(doc_sha256="0" * 64, extractor="test", reporting_basis="business_line", units=units),
                "SSP Group plc")  # fmt: skip
    assert [u.name for u in out.units] == ["Air", "Rail"]
