"""A document's page text: the primary reading (OCR, PDF text layer or iXBRL) for every page,
and a second, layout-aware reading (Docling) for the few pages a trigger chose."""

from __future__ import annotations

import hashlib
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class PageText(BaseModel):
    model_config = ConfigDict(frozen=True)

    page: int = Field(ge=1, description="1-based PDF page index")
    text: str
    method: Literal["ocr", "text_layer", "ixbrl", "layout"]
    mean_conf: float | None = None
    markdown: str | None = Field(default=None, description="layout readings: markdown (headings, tables)")

    @property
    def sha1(self) -> str:
        """Fingerprint of exactly this text; evidence records it so later drift is detectable."""
        return hashlib.sha1(self.text.encode("utf-8")).hexdigest()


class DocumentText(BaseModel):
    model_config = ConfigDict(frozen=True)

    doc_sha256: str = Field(min_length=64, max_length=64, description="sha256 of the raw filing")
    filer_company_number: str
    source_path: str
    made_up_date: str
    role: Literal["latest", "prior"]
    pages: dict[int, PageText]
    layout_pages: dict[int, PageText] = Field(default_factory=dict, description="trusted second readings only")

    def page_text(self, page: int, source: str = "primary") -> PageText | None:
        return (self.layout_pages if source == "layout" else self.pages).get(page)
