"""Business units: the draft an extractor returns, and the verified result we keep."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .evidence import Citation, Evidence

Basis = Literal["business_line", "product", "geography"]
ReportingBasis = Literal["business_line", "geography_only", "single_business", "mixed", "none_found"]


# What any extractor returns: pointers to lines only, no quote text.
class DraftUnit(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str = Field(min_length=1, max_length=120)
    description: str = Field(max_length=400)
    basis: Basis
    citations: list[Citation]


class DraftExcluded(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    reason: str
    citations: list[Citation] = []


class DraftExtraction(BaseModel):
    model_config = ConfigDict(frozen=True)

    doc_sha256: str
    extractor: str  # e.g. "model:qwen3.6:35b-mlx" or "rules"
    reporting_basis: ReportingBasis
    units: list[DraftUnit]
    excluded: list[DraftExcluded] = []
    flags: list[str] = []


# After citations are resolved and checked: what the pipeline stores.
class BusinessUnit(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    description: str
    basis: Basis
    evidence: list[Evidence] = Field(min_length=1)  # no evidence, no unit


class ExcludedItem(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    reason: str
    evidence: list[Evidence] = []


class UnitExtraction(BaseModel):
    model_config = ConfigDict(frozen=True)

    doc_sha256: str
    extractor: str
    reporting_basis: ReportingBasis
    units: list[BusinessUnit]
    excluded: list[ExcludedItem] = []
    flags: list[str] = []
