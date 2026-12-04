"""The answer key's format as pydantic models, so every draft is checked before it is merged.

Catches what eyes miss: a missing dimension, an unknown change type, a quote over the
word limit, a page number below 1, or a quote that names no page.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

DIMENSIONS = ("offering", "business_model", "problem_solved", "use_case", "customers")
NOT_STATED = "not stated in filing"
MAX_QUOTE_WORDS = 40


class _Loose(BaseModel):
    model_config = ConfigDict(extra="allow")  # drafts may carry notes and extra context


class Quoted(_Loose):
    page: int = Field(ge=1)
    printed_page: int | str | None = None
    quote: str = Field(min_length=3)

    @field_validator("quote")
    @classmethod
    def _short(cls, v: str) -> str:
        if len(v.split()) > MAX_QUOTE_WORDS:
            raise ValueError(f"quote longer than {MAX_QUOTE_WORDS} words")
        return v


class Dimension(_Loose):
    answer: str = Field(min_length=1)
    page: int | None = Field(default=None, ge=1)
    printed_page: int | str | None = None
    quote: str | None = None

    @model_validator(mode="after")
    def _cited_unless_not_stated(self) -> Dimension:
        if self.answer != NOT_STATED and not (self.page and self.quote):
            raise ValueError("an answer needs a page and a quote (or is 'not stated in filing')")
        if self.quote and len(self.quote.split()) > MAX_QUOTE_WORDS:
            raise ValueError(f"quote longer than {MAX_QUOTE_WORDS} words")
        return self


class Unit(Quoted):
    name: str = Field(min_length=1)
    basis: Literal["business_line", "product", "geography"]
    description: str
    dimensions: dict[str, Dimension] | None = None

    @field_validator("dimensions")
    @classmethod
    def _all_five(cls, v: dict | None) -> dict | None:
        if v is not None and set(v) != set(DIMENSIONS):
            raise ValueError(f"dimensions must be exactly {DIMENSIONS}, got {sorted(v)}")
        return v


class Change(Quoted):
    change: Literal["unchanged", "renamed", "added", "removed", "merged", "split"]
    doc: Literal["latest", "prior"]
    from_: list[str] = Field(alias="from")
    to: list[str]


class PriorYear(_Loose):
    made_up_date: str
    path: str
    units: list[str]
    changes: list[Change]
    unit_count_statement: Quoted | None = None


class ParentEvidence(Quoted):
    filer_company_number: str
    path: str


class ParentDecision(_Loose):
    table_entity: str
    decision: Literal["use_table_entity", "use_higher_parent"]
    chosen_filer: str
    reason: str = Field(min_length=20)
    evidence: list[ParentEvidence] = Field(min_length=1)


class Excluded(_Loose):
    name: str
    reason: str
    page: int | None = None
    quote: str | None = None


class Source(_Loose):
    filer_company_number: str
    made_up_date: str
    path: str


class GroupKey(_Loose):
    group_id: int
    group_name: str
    company_number: str
    source: Source
    reporting_basis: Literal["business_line", "geography_only", "single_business", "mixed", "none_found"]
    units: list[Unit]
    unit_count_statement: Quoted | None = None
    prior_year: PriorYear
    excluded: list[Excluded] = []
    parent_decision: ParentDecision | None = None
    notes: str = ""
    verified: bool

    def missing_dimensions(self) -> list[str]:
        return [u.name for u in self.units if u.dimensions is None]
