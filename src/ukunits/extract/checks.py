"""Code checks on a model's units (step C): what a model says is kept only if the page supports it.

Applied after `finalise` has cut each unit's quote from our page text:
  name_in_quote   the unit's name must appear in the lines it cites (OCR slips allowed), else rejected
  not_a_region    a name made only of place words is a region, never a unit (rule 3): moved to excluded
  not_central     corporate, other, eliminations, unallocated: moved to excluded (rule 2)
  count           a stated count that differs from the number of units: flagged for review
  single_business one unit for a single-business group is named after the group (rule 4)
  second_opinion  the rules extractor's units for the same filing, when given: disagreement flagged for review
Nothing here adds a unit; checks only remove, move or flag. Flags starting "review:" send the filing to a
human (scale plan: when a human should look).
"""

from __future__ import annotations

import re
from difflib import SequenceMatcher

from ..domain.units import ExcludedItem, UnitExtraction
from ..names import norm, same
from .places import is_region
from .rules.extractor import is_geography, is_non_unit, short_name

_STOP = {"and", "the", "of", "for", "in", "a", "an", "to", "&"}
# The rules extractor's word list called these regions on their own; alone they can be a business (M&S International is
# a franchise business), so they are left to the model unless a place is named with them.
_NOT_ALONE = {"global", "turkey"}


def _words(s: str) -> list[str]:
    return [w for w in norm(s).split() if w not in _STOP]


def name_in_text(name: str, text: str) -> bool:
    """Most of the name's words appear in the text, each allowing an OCR slip ('Civit' for 'Civil')."""
    want, have = _words(name), set(_words(text))
    if not want:
        return False
    hits = sum(any(w == h or (len(w) >= 5 and SequenceMatcher(None, w, h).ratio() >= 0.8) for h in have)
               for w in want)  # fmt: skip
    return hits >= max(1, round(0.6 * len(want)))


_LEGAL = re.compile(
    r"\b(?:public\s+limited\s+company|p\.?\s?l\.?\s?c\.?|limited|ltd|llp|company|co|holdings?|group|"
    r"incorporated|inc|corporation|international)\b\.?|\(\s*\)",
    re.I,
)


def group_brand(group_name: str) -> str:
    """The name a single-business group trades under (rule 4), from its registered name: the legal form and
    holding words dropped. 'The Sage Group plc' -> 'Sage'; 'SCOTT BADER COMPANY LIMITED' -> 'Scott Bader';
    'Samworth Brothers (Holdings) Limited' -> 'Samworth Brothers'; 'J.C. Bamford Excavators Limited (JCB)'
    -> 'JCB'. (`short_name` alone keeps 'Company', 'Public Company', 'The' and empty brackets.)"""
    if m := re.search(r"\(([^()]+)\)\s*$", group_name):  # a short trading name in brackets: '... (JCB)'
        inner, outer = m.group(1).strip(), group_name[: m.start()]
        if _LEGAL.sub("", inner).strip() and len(inner) < len(_LEGAL.sub("", outer).strip()):
            return inner
        group_name = outer if _LEGAL.sub("", outer).strip() else inner
    s = re.sub(r"\(([^()]*)\)", lambda m: "" if _LEGAL.sub("", m.group(1)).strip() == "" else m.group(0), group_name)
    s = _LEGAL.sub(" ", s)
    s = re.sub(r"^\s*the\s+", "", s, flags=re.I)
    s = re.sub(r"\s+", " ", s).strip(" ,.&-")
    if not s:
        return short_name(group_name)
    if s.isupper():  # registered names are often in capitals: 'SAMWORTH BROTHERS' -> 'Samworth Brothers'
        s = " ".join(w if len(w) <= 3 and w.isalpha() and w not in ("AND", "OF", "THE") else
                     w.lower() if w in ("AND", "OF", "THE") else "-".join(x.capitalize() for x in w.split("-"))
                     for w in s.split())  # fmt: skip
    return s


_TRAILING = re.compile(r"(?<![&\s])\s+(?:segments?|divisions?|operations|activities|business(?:es)?)$", re.I)


def plain_name(name: str) -> str:
    """'Bus operations' -> 'Bus', 'Engines division' -> 'Engines'; 'Oil production & operations' is kept."""
    name = re.sub(r"\s*(?:&|\band)\s+others?$", "", name, flags=re.I) or name  # 'Aftersales & other'
    if re.search(r"(?:&|\band)\s+\w+$", name):
        return name
    out = _TRAILING.sub("", name).strip()
    return out or name


# Convention C1: revenue split by type of sale ("Vehicle sales / Aftersales / Contract hire") is one business.
_SALE_TYPE = {
    "sale", "sales", "aftersale", "aftersales", "service", "services", "servicing", "parts", "rental", "rentals",
    "hire", "leasing", "lease", "fees", "fee", "royalty", "royalties", "licence", "license", "licensing",
    "commission", "commissions", "subscription", "subscriptions", "goods", "products", "repairs", "maintenance",
    "new", "used",  # motor retail: "New motor vehicles / Used motor vehicles / Aftersales" (development: Arnold Clark)
}  # fmt: skip
_SALE_LINK = {"and", "of", "the", "after", "vehicle", "vehicles", "motor", "car", "cars", "contract", "other",
              "spare", "finance", "income", "revenue"}  # fmt: skip


def is_sale_type(name: str) -> bool:
    """'Vehicle sales', 'Used motor vehicles', 'Contract hire and rental' -> True; 'Building Services', 'New Homes',
    'Rail' -> False."""
    words = norm(name).split()
    only_sale_words = all(w in _SALE_TYPE or w in _SALE_LINK for w in words)
    return bool(words) and only_sale_words and any(w in _SALE_TYPE for w in words)


def check(result: UnitExtraction, group_name: str, second_opinion: UnitExtraction | None = None) -> UnitExtraction:
    flags, units, excluded = list(result.flags), [], list(result.excluded)
    renamed = [u.model_copy(update={"name": plain_name(u.name)}) if plain_name(u.name) != u.name else u
               for u in result.units]  # fmt: skip
    flags += [f"generic_word_dropped:{u.name} -> {v.name}" for u, v in zip(result.units, renamed, strict=True)
              if u is not v]  # fmt: skip
    result = result.model_copy(update={"units": renamed})
    brand = short_name(group_name)
    sole = len(result.units) == 1 and result.reporting_basis in ("single_business", "geography_only")
    for u in result.units:
        quote = " ".join(e.quote for e in u.evidence)
        if sole:  # rule 4: the group itself is the unit; it is named after the group below
            units.append(u)
        elif not name_in_text(u.name, quote) and not same(u.name, brand):
            flags.append(f"rejected_unit_name_not_in_cited_text:{u.name}")
        elif is_region(u.name, brand) or (is_geography(u.name, brand) and norm(u.name) not in _NOT_ALONE):
            excluded.append(ExcludedItem(name=u.name, reason="region (moved by check)", evidence=u.evidence))
            flags.append(f"region_moved_to_excluded:{u.name}")
        elif is_non_unit(u.name):
            excluded.append(ExcludedItem(name=u.name, reason="central or residual (moved by check)",
                                         evidence=u.evidence))  # fmt: skip
            flags.append(f"central_moved_to_excluded:{u.name}")
        else:
            units.append(u)
    if len(units) >= 2 and all(is_sale_type(u.name) for u in units):  # C1: types of sale, one business
        flags.append("revenue_types_are_one_business: " + ", ".join(u.name for u in units))
        units = [units[0].model_copy(update={"description": "; ".join(u.description for u in units),
                                             "evidence": [e for u in units for e in u.evidence]})]  # fmt: skip
        result = result.model_copy(update={"reporting_basis": "single_business"})
    if len(units) == 1 and (result.reporting_basis == "single_business"
                            or (sole and result.reporting_basis == "geography_only")):  # fmt: skip
        # rule 4: one unit, named after the group. The group's brand unless the model's name, without its
        # legal form, is a shorter spelling of the same name ('Jaguar Land Rover' for '... Automotive plc').
        name, own = group_brand(group_name), group_brand(units[0].name)
        if same(own, name) and len(own) < len(name):
            name = own
        if name != units[0].name:
            flags.append(f"single_business_named_after_group:{units[0].name} -> {name}")
            units = [units[0].model_copy(update={"name": name})]
    basis = result.reporting_basis if units else "none_found"
    if not units:
        flags.append("review: no units found")
    if len(units) == 1 and basis not in ("single_business", "geography_only"):
        flags.append("review: one unit but not reported as a single business")
    stated = next((f for f in flags if f.startswith("stated_count: ")), None)
    if stated and (m := re.match(r"stated_count: (\d+)", stated)) and int(m.group(1)) != len(units):
        flags.append(f"review: stated count {m.group(1)} but {len(units)} units")
    if second_opinion is not None:
        other = [u.name for u in second_opinion.units]
        missing = [n for n in other if not any(same(n, u.name) for u in units)]
        extra = [u.name for u in units if not any(same(u.name, n) for n in other)]
        if missing or extra:
            flags.append(f"review: rules disagree (rules also found {missing}; rules did not find {extra})")
    return result.model_copy(update={"units": units, "excluded": excluded, "reporting_basis": basis, "flags": flags})


def problems(result: UnitExtraction) -> list[str]:
    """Check failures worth a second look by the model, in words the model can act on."""
    out = []
    regions = [f.split(":", 1)[1] for f in result.flags if f.startswith("region_moved_to_excluded:")]
    if regions:
        kept = [u.name for u in result.units]
        keep = f"Keep the business units you gave that are not areas ({', '.join(kept)}); " if kept else ""
        out.append(
            f"{', '.join(regions)} are geographic areas, which are never business units. {keep}Replace each "
            "area by the businesses or activities the pages describe inside it (reporting_basis mixed); if "
            "every segment is geographic, give the businesses the group describes as its parts "
            "(reporting_basis geography_only), or the group as one unit if it describes none."
        )
    for f in result.flags:
        if f.startswith("review: stated count"):
            out.append(
                f"The accounts state a count that differs from your units ({f.removeprefix('review: ')}). "
                "Check whether a named part was left out or one was added; keep your answer if it is right."
            )
    if not result.units and not regions:
        out.append("No unit survived the checks: every unit must be named in the lines its references point to.")
    return out
