"""The contract every unit extractor meets, whatever is inside it.

An extractor reads the pages step B located in one document (with their roles: segment
note, business description) and returns a DraftExtraction: unit names, descriptions and
Citations (line references). It never returns quote text; the
pipeline resolves and verifies citations afterwards (`extract.finalise`). Any other
implementation added later is held to the same evidence rules, with no change elsewhere.
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from ..domain.documents import DocumentText
from ..domain.units import DraftExtraction
from ..locate.locator import LocatedDocument


@runtime_checkable
class UnitExtractor(Protocol):
    name: str

    def extract(self, doc: DocumentText, located: LocatedDocument, group_name: str) -> DraftExtraction: ...
