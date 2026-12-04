"""Is a unit name a geographic area? (rule 3: regions are never units).

The rules extractor's word list (`rules/vocab.GEOGRAPHY`) held the places its 15 development filings used, so
names such as "Norway", "Argentina", "Southeast Asia" or "Core North America" passed as units on new groups. This
list is general instead: every country and the usual regional groupings, matched as phrases, plus the words that
qualify a region without making it a business ("core", "rest of", "emerging markets", "operations").

A name is a region when, after removing the group's own name, every word belongs to a place phrase or is a
qualifier, and at least one real place is present ("New Markets" or "Core" alone are not regions).
"""

from __future__ import annotations

import re

from ..names import norm

COUNTRIES = """
afghanistan albania algeria andorra angola antigua barbuda argentina armenia australia austria azerbaijan
bahamas bahrain bangladesh barbados belarus belgium belize benin bhutan bolivia bosnia herzegovina botswana
brazil brunei bulgaria burkina faso burundi cambodia cameroon canada cape verde chad chile china colombia
comoros congo costa rica croatia cuba cyprus czechia czech republic denmark djibouti dominica dominican
ecuador egypt el salvador equatorial guinea eritrea estonia eswatini ethiopia fiji finland france gabon gambia
georgia germany ghana greece grenada guatemala guinea bissau guyana haiti honduras hungary iceland india
indonesia iran iraq ireland israel italy ivory coast jamaica japan jordan kazakhstan kenya kiribati korea
kosovo kuwait kyrgyzstan laos latvia lebanon lesotho liberia libya liechtenstein lithuania luxembourg
madagascar malawi malaysia maldives mali malta mauritania mauritius mexico moldova monaco mongolia montenegro
morocco mozambique myanmar namibia nauru nepal netherlands new zealand nicaragua niger nigeria macedonia
norway oman pakistan palau panama papua new guinea paraguay peru philippines poland portugal qatar romania
russia rwanda samoa san marino saudi arabia senegal serbia seychelles sierra leone singapore slovakia
slovenia solomon islands somalia south africa sudan spain sri lanka suriname sweden switzerland syria taiwan
tajikistan tanzania thailand timor leste togo tonga trinidad tobago tunisia turkey turkiye turkmenistan
tuvalu uganda ukraine united arab emirates uae united kingdom uk great britain britain england scotland wales
northern ireland united states usa us america uruguay uzbekistan vanuatu venezuela vietnam yemen zambia
zimbabwe hong kong macau macao puerto rico greenland gibraltar jersey guernsey isle of man channel islands
roi
london midlands yorkshire scotland wales cornwall kent manchester birmingham glasgow edinburgh belfast dublin
cardiff leeds liverpool bristol newcastle paris tokyo sydney toronto frankfurt madrid milan amsterdam shanghai
beijing mumbai delhi riyadh doha dubai johannesburg chicago boston
"""
# Countries named in more than one word: matched as whole phrases so that 'Costa' or 'Jersey' alone are
# judged by the single-word list below, not as half a country.
PHRASES = [
    "antigua and barbuda", "bosnia and herzegovina", "burkina faso", "cape verde", "costa rica", "czech republic",
    "dominican republic", "el salvador", "equatorial guinea", "guinea bissau", "ivory coast", "new zealand",
    "papua new guinea", "san marino", "saudi arabia", "sierra leone", "solomon islands", "south africa",
    "sri lanka", "timor leste", "trinidad and tobago", "united arab emirates", "united kingdom", "great britain",
    "northern ireland", "united states", "united states of america", "hong kong", "puerto rico", "isle of man",
    "channel islands", "south korea", "north korea", "north macedonia", "republic of ireland",
    # UK regions and cities named in more than one word
    "east anglia", "home counties", "greater london", "south east", "north west", "north east", "south west",
    "west midlands", "east midlands", "new york", "los angeles", "san francisco", "hong kong",
    # regions
    "north america", "south america", "latin america", "central america", "middle east", "far east",
    "south east asia", "southeast asia", "south asia", "east asia", "central asia", "asia pacific",
    "sub saharan africa", "north africa", "west africa", "east africa", "southern africa", "central europe",
    "eastern europe", "western europe", "northern europe", "southern europe", "continental europe",
    "rest of world", "rest of the world", "rest of europe", "rest of asia", "emerging markets",
    "developed markets", "growth markets", "international markets", "overseas markets", "uk and ireland",
    "uk and roi", "greater china", "mainland china", "nordic countries", "baltic states", "iberian peninsula",
]  # fmt: skip
REGIONS = {
    "europe", "european", "asia", "asian", "africa", "african", "americas", "american", "america", "oceania",
    "australasia", "pacific", "apac", "emea", "emeaa", "eimea", "ukimea", "mena", "amea", "apme", "latam",
    "eeme", "eemea", "cemea", "ceemea", "emena", "imea", "mea",
    "nordics", "nordic",
    "scandinavia", "benelux", "dach", "iberia", "baltics", "caribbean", "gulf", "levant", "anz", "cee", "cis",
    "international", "global", "worldwide", "overseas", "domestic", "regional",
}  # fmt: skip
# Alone, these name an area of the group's operations ("Regional" bus companies outside London; "Overseas" or
# "International" beside the home market), not a business
ALONE = {"regional", "overseas", "international"}
SINGLE_PLACES = {w for w in COUNTRIES.split() if len(w) > 2 or w in ("uk", "us")} | REGIONS
# Ambiguous as a name on their own (a business could be called this): they count only next to a real place.
WEAK = {
    "new", "central", "eastern", "western", "northern", "southern", "north", "south", "east", "west",
    "northeast", "northwest", "southeast", "southwest", "greater", "rest", "of", "the", "and", "republic",
    "states", "united", "core", "emerging", "developed", "markets", "market", "region", "regions", "operations",
    "countries", "world", "territories", "other", "mainland", "continental", "coast", "islands", "jersey",
    "georgia", "jordan", "chad", "niger", "turkey", "guinea", "dominica", "grenada", "costa", "global", "international",
    "domestic", "overseas", "regional", "worldwide", "gulf", "pacific",
}  # fmt: skip
_PHRASE = re.compile(r"\b(?:" + "|".join(sorted((re.escape(p) for p in PHRASES), key=len, reverse=True)) + r")\b")


def is_region(name: str, brand: str = "") -> bool:
    """'Norway', 'Southeast Asia', 'Core North America', 'UK & Ireland', 'Rest of World' -> True;
    'Costa', 'New Markets', 'Global Solutions', 'International Distribution' -> False."""
    s = norm(name)
    own = set(norm(brand).split())
    s = " ".join(w for w in s.split() if w not in own)
    s, places = _PHRASE.subn(" ", s)
    words = s.split()
    if not words:
        return places > 0
    if words == [w for w in words if w in ALONE] and len(words) == 1:
        return True
    if not all(w in SINGLE_PLACES or w in WEAK for w in words):
        return False
    return places > 0 or any(w in SINGLE_PLACES and w not in WEAK for w in words)
