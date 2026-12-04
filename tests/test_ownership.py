from ukunits.companies_house.ownership import corporate_owners, normalise_company_number, walk_up


def test_normalise_company_number():
    assert normalise_company_number("564955") == "00564955"
    assert normalise_company_number("SC 616836") == "SC616836"
    assert normalise_company_number("HRB 12345") is None
    assert normalise_company_number(None) is None


def psc(name, number, country="England", majority=True, ceased=False):
    return {
        "kind": "corporate-entity-person-with-significant-control",
        "name": name,
        "identification": {"registration_number": number, "country_registered": country},
        "natures_of_control": ["ownership-of-shares-75-to-100-percent"] if majority else [],
        **({"ceased_on": "2020-01-01"} if ceased else {}),
    }


def test_corporate_owners_skips_ceased_and_marks_foreign():
    owners = corporate_owners({"items": [psc("Old", "1", ceased=True), psc("HK Co", "999", country="Hong Kong")]})
    assert [(o["name"], o["uk_registered"]) for o in owners] == [("HK Co", False)]


class FakeRegistry:
    def __init__(self, pscs, profiles):
        self.pscs, self.profiles = pscs, profiles

    def psc(self, number):
        return self.pscs.get(number)

    def company(self, number):
        return self.profiles.get(number)


def profile(name, accounts_type):
    return {"company_name": name, "company_status": "active", "accounts": {"last_accounts": {"type": accounts_type}}}


def test_walk_up_reports_highest_uk_group_filer():
    reg = FakeRegistry(
        pscs={
            "00000001": {"items": [psc("Mid", "2")]},
            "00000002": {"items": [psc("Top", "3")]},
            "00000003": {"items": [psc("Fund", "X1", country="Luxembourg")]},
        },
        profiles={"00000002": profile("Mid", "full"), "00000003": profile("Top", "group")},
    )
    result = walk_up(reg, "00000001")
    assert result["higher_uk_group_filer"]["company_number"] == "00000003"
    assert result["ownership_chain"][-1]["non_uk_owners"] == ["Fund"]


def test_walk_up_listed_plc_without_psc_register():
    result = walk_up(FakeRegistry({}, {}), "00000001")
    assert result == {"psc_status": "not_available", "ownership_chain": [], "higher_uk_group_filer": None}


def test_walk_up_stops_when_the_register_gives_another_companys_number():
    reg = FakeRegistry(
        pscs={"00000001": {"items": [psc("Cooper Acquisitions Limited", "2")]},
              "00000002": {"items": [psc("Unrelated Topco", "3")]}},
        profiles={"00000002": profile("ARGENTA HOLDCO LIMITED", "full"),
                  "00000003": profile("Unrelated Topco", "group")},
    )  # fmt: skip
    result = walk_up(reg, "00000001")
    assert result["higher_uk_group_filer"] is None
    assert result["ownership_chain"][-1]["psc_number_name_mismatch"]["psc_name"] == "Cooper Acquisitions Limited"
