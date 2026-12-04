"""Words the rules extractor recognises, kept as data so they can be read and extended."""

from __future__ import annotations

import re

NUMBER_WORDS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
    "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12,
}  # fmt: skip
_NUMBER = r"(?:" + "|".join(NUMBER_WORDS) + r"|\d{1,2})"

# What groups call their parts. "product" ones mark the units' basis as product (rule: Unilever).
PART_WORDS = (
    r"(?:(?:reportable|operating|business|major\s+business|main|key|key\s+market|core)\s+)?"
    r"(?:segments?|divisions?|business\s+groups?|product\s+(?:areas?|categories|groups?)|sectors?|businesses"
    r"|business\s+units?|engines?\s+for\s+growth|market\s+units?)"
)
PRODUCT_PARTS = re.compile(r"product\s+(?:areas?|categories|groups?)", re.I)

# "three reportable segments:", "the following segments:", "from four divisions to five:",
# "two Engines for growth (Consult and Construct)", "comprises of four Business Groups:",
# and between commas after a count: "its two geographical segments, North America and International, to"
LIST_INTRO = re.compile(
    r"(?:(?P<count>\b" + _NUMBER + r")\s+(?:\w+\s+){0,2}?)?(?P<parts>" + PART_WORDS + r")\b"
    r"(?:\s+to\s+(?P<count2>" + _NUMBER + r"))?"
    r"(?:\s+(?P<of>of)\s+(?=[A-Z])|(?:(?!\b(?:segments?|divisions?|sectors?|businesses|units?)\b)[^.:;()]){0,60}?"
    r"(?P<open>:|\()|\s*(?P<comma>,))",
    re.I,
)
# A count without a list: "five key market sectors", "four reportable segments".
COUNT_STATEMENT = re.compile(r"\b(?P<count>" + _NUMBER + r")\s+(?:\w+\s+){0,2}?(?P<parts>" + PART_WORDS + r")\b", re.I)

# Rule 2: not units. Searched for anywhere in the (normalised) name.
NON_UNIT = re.compile(
    r"\b(?:corporate|inter\s*segment|eliminations?|unallocated|hq|head\s*office|central\s+(?:activities|costs)"
    r"|group\s+(?:functions|services|costs)|legacy)\b|^other\b|^all\s*other\b|^allother\b|^central$|^rest\s+of\s+(?:the\s+)?group$",
    re.I,
)

# Sentences that make a named part a former unit (a demerger, a sale): rule 6.
DISCONTINUED = (
    r"(?:de-?merger|disposal|sale)\s+of\s+(?:the\s+)?{name}\b",
    r"\b{name}\s+(?:business\s+|division\s+|segment\s+|engine\s+)?(?:was|has\s+been|is|were)\s+"
    r"(?:demerged|sold|disposed|classified\s+as\s+(?:held\s+for\s+sale|discontinued)|presented\s+as\s+discontinued)",
)

# A group with one business says so.
SINGLE_BUSINESS = re.compile(
    r"single\s+class\s+of\s+business|one\s+class\s+of\s+business|(?:a\s+)?single\s+(?:operating|reportable|business)"
    r"\s+segment|only\s+one\s+(?:operating|reportable)\s+segment",
    re.I,
)

# Regions (rule 3). A name made only of these words (and connectors) is a geography.
GEOGRAPHY = {
    "uk", "united", "kingdom", "roi", "ireland", "republic", "of", "europe", "european", "central", "eastern",
    "western", "northern", "southern", "north", "south", "east", "west", "america", "americas", "american", "latin",
    "us", "usa", "states", "canada", "asia", "asian", "pacific", "apac", "australia", "new", "zealand", "australasia",
    "middle", "africa", "india", "china", "greater", "hong", "kong", "japan", "international", "rest", "world",
    "global", "emea", "ukimea", "eimea", "nordics", "nordic", "scandinavia", "germany", "france", "spain", "iberia",
    "portugal", "poland", "turkey", "turkiye", "brazil", "chile", "mexico", "and", "the", "&", "regions", "region",
    "markets", "overseas", "domestic", "czech", "hungary", "slovakia", "netherlands", "benelux", "italy", "far",
}  # fmt: skip

# Table rows that are figures, not parts of the group.
GENERIC_LABEL = re.compile(
    r"^(?:total|revenue|revenues|turnover|sales|group|underlying|adjusted|statutory|reported|operating|profit|loss|"
    r"gross|net|external|intra|inter|eliminations?|depreciation|amortisation|impairment|capital|assets?|liabilit|"
    r"cash|finance|tax|share|investments?|employees?|headline|non|ebitda|ebit|margin|costs?|segment|segmental|"
    r"continuing|discontinued|year|at\s|less|add|of\swhich|notes?|restated|represented|items?|other\s+income|"
    r"result|results|basic|diluted|earnings|dividends?|interest|goodwill|inventor|trade|current|non-current|"
    r"property|right|lease|provisions?|deferred|pension|exchange|foreign|currency|growth|change|movement)",
    re.I,
)

# Words that make a table label or heading a figure, a document title or a note, wherever they appear.
NOT_A_PART = re.compile(
    r"\d|£|€|\$|\b(?:revenues?|income|costs?|expenses?|assets?|liabilit\w*|receivables?|payables?|wip|loans?|profit"
    r"|loss|margin|ebitda|tax|cash|depreciation|amortisation|impairment|report|annual|statements?|notes?|total"
    r"|adjustments?|reportable|analysis|year|ended|continued|page|contents|glance|performance|highlights)\b",
    re.I,
)

# Region words that are not places on their own: a name needs one word outside this set to be a region.
WEAK_GEOGRAPHY = {
    "new", "markets", "central", "eastern", "western", "northern", "southern", "north", "south", "east", "west",
    "greater", "overseas", "domestic", "regions", "region", "united", "republic", "states", "of", "and", "the", "&",
    "rest", "far", "latin",
}  # fmt: skip
