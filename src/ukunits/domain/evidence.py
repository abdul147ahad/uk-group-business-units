"""Citations (what an extractor points at) and Evidence (the text that pointer resolves to).

Extractors never write quotes. They return a Citation: document, page and a range of
numbered lines. Only `evidence.resolver.Resolver` turns a Citation into Evidence by
slicing the stored page text, so a quote cannot be paraphrased, invented or mis-copied,
and its page number cannot disagree with where the text actually is.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

MAX_LINES = 8  # a citation is a passage, not a page
MAX_QUOTE_CHARS = 700


class Citation(BaseModel):
    model_config = ConfigDict(frozen=True)

    doc_sha256: str = Field(min_length=64, max_length=64)
    page: int = Field(ge=1)
    first_line: int = Field(ge=1)
    last_line: int = Field(ge=1)
    source: Literal["primary", "layout"] = Field(
        default="primary",
        description="which reading of the page: primary (OCR/text layer/iXBRL) or layout (vision model or Docling)",
    )

    @model_validator(mode="after")
    def _range(self) -> Citation:
        if self.last_line < self.first_line:
            raise ValueError("last_line before first_line")
        if self.last_line - self.first_line + 1 > MAX_LINES:
            raise ValueError(f"citation spans more than {MAX_LINES} lines")
        return self

    @property
    def ref(self) -> str:
        """Readable reference, e.g. 'p136.L12-L13', or 'p8.L3-L5 (layout)' for the Docling reading."""
        tail = f"-L{self.last_line}" if self.last_line != self.first_line else ""
        reading = " (layout)" if self.source == "layout" else ""
        return f"p{self.page}.L{self.first_line}{tail}{reading}"


class Evidence(BaseModel):
    """A citation together with the exact text it covers. Built only by the Resolver."""

    model_config = ConfigDict(frozen=True)

    citation: Citation
    quote: str = Field(min_length=1, max_length=MAX_QUOTE_CHARS)
    char_start: int = Field(ge=0)
    char_end: int = Field(ge=1)
    page_text_sha1: str = Field(min_length=40, max_length=40)

    @model_validator(mode="after")
    def _consistent(self) -> Evidence:
        if self.char_end - self.char_start != len(self.quote):
            raise ValueError("quote length does not match its character span")
        return self

    @property
    def display_quote(self) -> str:
        """Quote on one line for output (line breaks are OCR layout, not content)."""
        return " ".join(self.quote.split())
