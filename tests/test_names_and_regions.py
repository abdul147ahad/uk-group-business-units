"""Unit names and regions: regions from a full gazetteer, brand names for one-unit groups, generic words
dropped, and the scoring rule for name variants."""

from ukunits.extract.checks import group_brand, plain_name
from ukunits.extract.places import is_region


def test_regions_are_recognised_as_phrases_with_qualifiers():
    for name in ["Norway", "Southeast Asia", "Core North America", "Core Emerging Markets", "UK & ROI",
                 "Rest of World", "Continental Europe", "London", "Asia Pacific", "EMEAA", "Regional"]:  # fmt: skip
        assert is_region(name), name


def test_businesses_and_ambiguous_words_alone_are_not_regions():
    for name in ["Costa", "Jersey", "New Markets", "Global", "Essential Home", "Integrated Gas", "Very Ireland",
                 "Boston Scientific", "Regional Bus"]:  # fmt: skip
        assert not is_region(name), name


def test_brand_drops_legal_form_and_holding_words():
    assert group_brand("The Sage Group plc") == "Sage"
    assert group_brand("SCOTT BADER COMPANY LIMITED") == "Scott Bader"
    assert group_brand("Samworth Brothers (Holdings) Limited") == "Samworth Brothers"
    assert group_brand("J.C. Bamford Excavators Limited (JCB)") == "JCB"
    assert group_brand("British United Provident Association Limited (Bupa)") == "Bupa"
    assert group_brand("THE GO-AHEAD GROUP LIMITED") == "Go-Ahead"


def test_generic_trailing_words_are_dropped_but_not_parts_of_a_name():
    assert plain_name("Bus operations") == "Bus"
    assert plain_name("Aftersales & other") == "Aftersales"
    assert plain_name("Oil production & operations") == "Oil production & operations"
    assert plain_name("Financial Services") == "Financial Services"


def test_scoring_convention_4_names(monkeypatch):
    from ukunits.names import same_unit

    assert same_unit("Aftersales & other", "Aftersales")
    assert same_unit("Bus operations", "Bus")
    assert same_unit("Bibby Marine", "Marine", "Bibby Line")
    assert not same_unit("Tesco Bank", "Tesco", "Tesco")
    assert not same_unit("Construction services", "Property")
    monkeypatch.setenv("NAME_MATCH", "strict")
    assert not same_unit("Aftersales & other", "Aftersales")
