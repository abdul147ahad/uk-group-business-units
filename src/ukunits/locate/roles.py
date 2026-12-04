"""What each kind of page we look for says, written as data: patterns and how much each counts.

Two roles feed unit extraction:
  segment_note          the note that splits the group's results (segments, divisions, or
                        for private groups turnover by class of business)
  business_description  where the group says what it does ("At a glance", "Principal activities")

A heading pattern scores once if any short line on the page matches it (headings can sit
halfway down a page). A body pattern scores per occurrence, up to its cap.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

# "7. ", "5, ", "Note 2 ", "3 "; OCR may read a digit as "§", "$", "Z" or "S" ("§, Turnover", "Z Segmental")
# also "Note 2: Operating segments", and OCR's "Note'2:"
_NUM = r"^(?:note\s*['’.]?\s*)?(?:\d{1,2}|[§$ZS](?=[\s.,):]))\s*[.,):]?\s*"


@dataclass(frozen=True)
class Pattern:
    name: str
    regex: re.Pattern
    weight: float
    cap: int = 1  # body patterns: occurrences counted at most this many times


@dataclass(frozen=True)
class Role:
    name: str
    headings: list[Pattern]
    body: list[Pattern] = field(default_factory=list)
    keep: int = 2  # best pages kept per document
    min_score: float = 5.0
    front_bonus: float = 0.0  # added for pages in the first FRONT_SHARE of the document


def _p(name: str, regex: str, weight: float, cap: int = 1) -> Pattern:
    return Pattern(name, re.compile(regex, re.I | re.M), weight, cap)


SEGMENT_NOTE = Role(
    name="segment_note",
    headings=[
        _p(
            "numbered segment heading",
            _NUM + r"(?:segment(?:al)?\s+(?:information|analysis|reporting|results)"
            r"|operating\s+segments?|business\s+segments?|divisional\s+(?:analysis|information))",
            10,
        ),
        _p(
            "segment heading",
            r"^(?:segment(?:al)?\s+(?:information|analysis|reporting)|reporting\s+segments"
            r"|analysis\s+by\s+(?:operating\s+)?segment)",
            4,
        ),
        _p(
            "numbered turnover/revenue note",
            _NUM + r"(?:turnover|revenue|gross\s+revenue|analysis\s+of\s+(?:turnover|revenue))\b",
            3,
        ),
    ],
    body=[
        _p("reportable segments", r"\breportable\s+segments?\b", 2, cap=3),
        _p("operating segments", r"\boperating\s+segments?\b", 1, cap=3),
        _p("chief operating decision maker", r"\bchief\s+operating\s+decision\s+maker\b|\bCODM\b", 3),
        _p(
            "revenue by class of business",
            r"\b(?:class|type)\s+of\s+business\b|\bby\s+(?:activity|division|business)\b",
            4,
        ),
    ],
    keep=2,
    min_score=5.0,
)

BUSINESS_DESCRIPTION = Role(
    name="business_description",
    headings=[
        _p("at a glance", r"\bat\s*a\s*glance\b", 8),
        _p("principal activities", r"^principal\s+activit(?:y|ies)\b", 7),
        _p(
            "our businesses/divisions/sectors",
            r"^(?:our|the\s+group'?s?)\s+(?:businesses|divisions|sectors|segments|brands)\b",
            6,
        ),
        _p("value our businesses bring", r"\bvalue\s+our\s+businesses\b", 6),
        _p("business model", r"^(?:our\s+)?business(?:es)?\s+model\b", 5),
        _p("business review", r"^(?:review\s+of\s+the\s+business|business\s+review)\b", 5),
        _p("what we do", r"^what\s+we\s+do\b", 5),
        _p("who we are", r"^who\s*$|^who\s+we\s+are\b", 4),
    ],
    body=[
        _p("we provide", r"\bwe\s+provide\b", 1),
        _p("parts named", r"\b(?:divisions?|sectors?|businesses)\b", 0.3, cap=10),
    ],
    keep=2,
    min_score=5.0,
    front_bonus=2.0,  # annual reports describe the business up front; similar pages deep inside are about one part
)

FRONT_SHARE = 0.2

# Pages that name the group's parts but are never the source: penalties apply to both roles.
PENALTIES = [
    _p("auditor's report", r"independent\s+auditor", -6),
    _p("remuneration report", r"^remuneration\b|remuneration\s+committee\s+report", -4),
    _p("glossary", r"^glossary\b|alternative\s+performance\s+measures", -4),
]

ROLES = (SEGMENT_NOTE, BUSINESS_DESCRIPTION)
