"""How a group's units changed since the prior year's accounts.

`unchanged` includes a change of wording only (the brief). A change is evidenced the same way
a unit is: citations proposed by the comparer, resolved to exact text by the Resolver.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .evidence import Citation, Evidence

ChangeKind = Literal["unchanged", "renamed", "added", "removed", "merged", "split"]


class DraftChange(BaseModel):
    model_config = ConfigDict(frozen=True, populate_by_name=True)

    kind: ChangeKind
    from_: list[str] = Field(alias="from", description="prior-year unit names (empty for added)")
    to: list[str] = Field(description="latest-year unit names (empty for removed)")
    citations: list[Citation] = []
    flags: list[str] = []


class UnitChange(BaseModel):
    model_config = ConfigDict(frozen=True, populate_by_name=True)

    kind: ChangeKind
    from_: list[str] = Field(alias="from")
    to: list[str]
    evidence: list[Evidence] = []
    flags: list[str] = []
