"""What a sentence answering each dimension tends to say, written as data.

Each cue is a pattern and a weight; a sentence's score for a dimension is the sum of the weights of
the cues it contains. A dimension is answered only by a sentence reaching its minimum score;
otherwise it is "not stated in filing". NOISE marks sentences about the report, pay or emissions,
which name units without describing them.
"""

from __future__ import annotations

import re

DIMENSIONS = ("offering", "business_model", "problem_solved", "use_case", "customers")
NOT_STATED = "not stated in filing"


def _c(*cues: tuple[str, float]) -> list[tuple[re.Pattern, float]]:
    return [(re.compile(p, re.I), w) for p, w in cues]


CUES = {
    "offering": _c(
        (
            r"\bis\s+(?:an?|the)\s+(?:\w+\s+){0,3}(?:leader|manufacturer|producer|provider|operator|wholesaler|retailer"
            r"|supplier|developer|business|brand|specialist)",
            3,
        ),
        (
            r"\b(?:manufactur\w*|design\w*|produc\w*|provid\w*|offer\w*|sell\w*|suppl\w*|develop\w*|portfolio"
            r"|solutions|brands|capabilit\w*|categor\w*|range\s+of|operat\w*)\b",
            2,
        ),
        (r"\b(?:comprises|includes|consists\s+of)\b", 1),
    ),
    "business_model": _c(
        (r"\brevenues?\s+(?:is|are)\s+(?:derived|generated|earned)|\brevenue\s+from\b|\bsale\s+of\b", 4),
        (
            r"\b(?:long-term\s+service\s+agreements?|aftermarket|recurring|subscriptions?|fees|commission|licen[cs]\w*"
            r"|royalt\w*|franchis\w*|leased|tenanted|rental|installed\s+base|monetis\w*|monetiz\w*|cash\s+generative"
            r"|wholesale|managed\s+pubs|contracts?)\b",
            2,
        ),
        (r"\b(?:sells?|charges?|earns?|pricing)\b", 1),
    ),
    "customers": _c(
        (
            r"\b(?:customers?|clients?)\s+(?:include|including|such\s+as|range\s+from)|\borders?\s+(?:included|from)\b"
            r"|\bon\s+behalf\s+of\b|\bwe\s+(?:serve|work\s+with)\b",
            4,
        ),
        (
            r"\b(?:customers?|clients?|consumers?|patients?|airlines?|governments?|ministr(?:y|ies)\s+of|armed\s+forces"
            r"|operators|retailers|caterers|households|policyholders|tenants|shoppers|members)\b",
            2,
        ),
        (r"\bserv(?:es|ing)\b", 1),
    ),
    "use_case": _c(
        (r"\bused\s+(?:in|for|by|to|across)\b|\bfor\s+use\s+in\b|\bapplications?\b|\bpower(?:s|ing)\s+\w+", 3),
        (
            r"\b(?:in|across|for)\s+(?:the\s+)?(?:\w+\s+){0,2}(?:markets?|sectors?|industr\w+|aircraft|vessels"
            r"|sites|environments?|processes)\b",
            2,
        ),
    ),
    "problem_solved": _c(
        (r"\bhelp(?:s|ing)?\s+(?:\w+\s+){0,3}(?:to\s+)?\w+|\benabl\w+\s+\w+\s+to\b|\bso\s+that\b|\bsolv\w+", 3),
        (
            r"\b(?:reduc\w+|protect\w*|improv\w+|efficien\w+|safety|safer|secur\w+|resilien\w+|decarboni[sz]\w+"
            r"|sustainab\w+|reliab\w+|affordab\w+)\b",
            1.5,
        ),
        (r"\b(?:challenges?|threats?)\b", 1),
    ),
}

MIN_SCORE = {"offering": 3, "business_model": 4, "problem_solved": 4.5, "use_case": 3, "customers": 3}

# The year's results describe performance, not the business: 'sales volumes were 22% lower than in 2024'.
PERFORMANCE = re.compile(
    r"\b(?:increased|decreased|declined|grew|fell|rose|compared\s+(?:with|to)|year-on-year|versus|outlook|guidance"
    r"|final\s+investment\s+decisions?|million|billion|bn)\b|\d+(?:\.\d+)?\s?%|[£$€]\s?\d",
    re.I,
)

NOISE = re.compile(
    r"\b(?:remuneration|bonus|directors?|board|auditors?|KPIs?|tCO2e?|scope\s+[123]|employees|colleagues|dividends?"
    r"|share\s+price|shareholders|this\s+report|see\s+page|page\s+\d+|annual\s+report)\b",
    re.I,
)
