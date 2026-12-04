"""Which pages get a second reading by Docling, and why (chosen where plain OCR measurably misses text).

Tesseract reads every page. Docling re-reads a scanned page when a trigger fires:
  key_page        a page locate selected (segment note, business description)
  extraction_gap  a page the extractor asks for because a cross-check failed
  ocr_struggled   another candidate page where Tesseract was unsure of many words, or
                  where text runs in side-by-side columns
Key pages come first, then gaps, then struggled pages (most unsure first), up to a cap.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from . import signals
from .locator import LocatedDocument


class LayoutJob(BaseModel):
    model_config = ConfigDict(frozen=True)

    page: int = Field(ge=1)
    triggers: list[str] = Field(min_length=1)


def plan(
    located: LocatedDocument,
    page_records: dict[int, dict],
    *,
    max_pages: int,
    low_conf_share: float,
    gap_pages: tuple[int, ...] = (),
) -> list[LayoutJob]:
    """`page_records` are the read step's records ({"text", "method", "words", ...}).

    Pages with a text layer or from iXBRL are exact already, so only OCR'd pages qualify.
    """
    scanned = {n for n, r in page_records.items() if r.get("method") == "ocr"}
    triggers: dict[int, list[str]] = {}
    for n in located.selected_pages():
        triggers.setdefault(n, []).append("key_page")
    for n in gap_pages:
        triggers.setdefault(n, []).append("extraction_gap")
    struggled = []
    for n in set(located.all_pages()) - set(triggers):
        words = page_records.get(n, {}).get("words", [])
        share = signals.low_confidence_share(words)
        if share >= low_conf_share:
            struggled.append((share, n, "ocr_struggled: low confidence"))
        elif signals.text_columns(words) >= 2:
            struggled.append((0.0, n, "ocr_struggled: columns"))
    struggled.sort(key=lambda s: (-s[0], s[1]))  # most unsure first
    for _, n, why in struggled:
        triggers[n] = [why]

    key = sorted(n for n, t in triggers.items() if "key_page" in t)
    gaps = [n for n in gap_pages if n not in key]
    ordered = [n for n in dict.fromkeys([*key, *gaps, *(n for _, n, _ in struggled)]) if n in scanned]
    return [LayoutJob(page=n, triggers=triggers[n]) for n in ordered[:max_pages]]
