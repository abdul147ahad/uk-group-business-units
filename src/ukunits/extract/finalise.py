"""Turn any extractor's draft into verified units: resolve every citation, drop what fails.

A unit keeps only citations that resolve to real lines of our page text. A unit left
with no evidence is rejected and recorded in `flags`, so nothing unsupported reaches
the output ("invents none") and every rejection is visible for review.
"""

from __future__ import annotations

from ..domain.evidence import Citation, Evidence
from ..domain.units import BusinessUnit, DraftExtraction, ExcludedItem, UnitExtraction
from ..evidence.resolver import CitationError, Resolver


def _resolve_all(resolver: Resolver, citations: list[Citation], owner: str, flags: list[str]) -> list[Evidence]:
    out = []
    for c in citations:
        if c.doc_sha256 != citations[0].doc_sha256:
            flags.append(f"mixed_documents:{owner}")
        try:
            out.append(resolver.resolve(c))
        except CitationError as e:
            flags.append(f"bad_citation:{owner}:{e}")
    return out


def finalise(draft: DraftExtraction, resolver: Resolver) -> UnitExtraction:
    flags = list(draft.flags)
    units = []
    for u in draft.units:
        evidence = _resolve_all(resolver, u.citations, u.name, flags)
        if not evidence:
            flags.append(f"rejected_unit_no_evidence:{u.name}")
            continue
        units.append(BusinessUnit(name=u.name, description=u.description, basis=u.basis, evidence=evidence))
    excluded = [
        ExcludedItem(name=x.name, reason=x.reason, evidence=_resolve_all(resolver, x.citations, x.name, flags))
        for x in draft.excluded
    ]
    reporting_basis = draft.reporting_basis if units else "none_found"
    return UnitExtraction(
        doc_sha256=draft.doc_sha256,
        extractor=draft.extractor,
        reporting_basis=reporting_basis,
        units=units,
        excluded=excluded,
        flags=flags,
    )
