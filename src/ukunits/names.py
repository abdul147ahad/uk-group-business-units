"""Comparing names of business units across spellings, readings and years."""

from __future__ import annotations

import os
import re
from difflib import SequenceMatcher

# A trailing word that does not change what a unit is: 'Aged care services' = 'Aged care'.
SUFFIXES = {"services", "segment", "division", "business", "businesses", "sector", "unit", "group", "limited", "plc"}


def norm(name: str) -> str:
    """Comparable form: lower case, '&' as 'and', punctuation and spacing evened out."""
    s = name.lower().replace("&amp;", "&").replace("&", " and ")
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def same(a: str, b: str) -> bool:
    """Two spellings of one name: OCR slips ('Civit Aerospace'), '&' vs 'and', or a trailing
    'services'/'segment' word. A one-word name never absorbs a longer one ('Swire' is not
    'Swire Properties')."""
    x, y = norm(a), norm(b)
    if not x or not y:
        return False
    if x == y or SequenceMatcher(None, x, y).ratio() >= 0.9:
        return True
    shorter, longer = sorted((x, y), key=len)
    extra = len(longer.split()) - len(shorter.split())
    if extra != 1 or not (longer.startswith(shorter + " ") or longer.endswith(" " + shorter)):
        return False
    added = (longer[len(shorter) :] if longer.startswith(shorter) else longer[: -len(shorter)]).strip()
    return added in SUFFIXES or len(shorter.split()) >= 2


def mention(name: str) -> re.Pattern:
    """A pattern finding `name` in running text: any case, '&' or 'and', any spacing or line break."""
    words = [re.escape(w) for w in re.split(r"\s+|(?=&)|(?<=&)", name.replace("&amp;", "&")) if w.strip()]
    parts = ["(?:&|and)" if w == "&" else w for w in words]
    return re.compile(r"(?<![A-Za-z])" + r"\s*".join(parts) + r"(?![A-Za-z])", re.I)


# Scoring convention C4 (eval/ANSWER_KEY_RULES.md; applied to every version and sample alike):
# names that differ only by a trailing '& other', 'operations', 'activities', 'segment', 'division' or
# 'business', or by the group's own brand in front, are one unit ('Aftersales & other' = 'Aftersales',
# 'Bus operations' = 'Bus', 'Bibby Marine' = 'Marine'). NAME_MATCH=strict reproduces the scores recorded
# before the convention.
_TAIL = re.compile(r"\s+(?:and\s+others?|operations|activities|segments?|divisions?|business(?:es)?)$")
_NOT_BRAND = {"and", "the", "of", "group", "plc", "limited", "company", "holdings"}


def _core(name: str, brand_words: set[str]) -> str:
    words = _TAIL.sub("", norm(name)).split()
    while len(words) > 1 and words[0] in brand_words:
        words = words[1:]
    return " ".join(words)


def same_unit(a: str, b: str, brand: str = "") -> bool:
    """`same`, plus scoring convention 4 unless NAME_MATCH=strict."""
    if same(a, b):
        return True
    if os.environ.get("NAME_MATCH", "lenient") == "strict":
        return False
    words = set(norm(brand).split()) - _NOT_BRAND
    x, y = _core(a, words), _core(b, words)
    return bool(x) and bool(y) and same(x, y)
