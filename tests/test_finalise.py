"""Any extractor's draft goes through the same checks. A stand-in extractor shows it."""

import pytest

from tests.conftest import PAGE_136, SHA
from ukunits.domain.evidence import Citation
from ukunits.domain.units import DraftExcluded, DraftExtraction, DraftUnit
from ukunits.evidence.resolver import Resolver
from ukunits.extract import registry
from ukunits.extract.base import UnitExtractor
from ukunits.extract.finalise import finalise


def cite(page, first, last=None):
    return Citation(doc_sha256=SHA, page=page, first_line=first, last_line=last or first)


class StubExtractor:
    """Returns a fixed draft: one good unit, one with a bad pointer, one with only bad pointers."""

    name = "stub"

    def extract(self, doc, located, group_name):
        return DraftExtraction(
            doc_sha256=doc.doc_sha256,
            extractor=self.name,
            reporting_basis="business_line",
            units=[
                DraftUnit(
                    name="Civil Aerospace", description="Aero engines", basis="business_line", citations=[cite(136, 5)]
                ),
                DraftUnit(
                    name="Defence",
                    description="Military engines",
                    basis="business_line",
                    citations=[cite(136, 6), cite(136, 99)],
                ),
                DraftUnit(
                    name="Space Tourism",
                    description="Not in the filing",
                    basis="business_line",
                    citations=[cite(500, 1)],
                ),
            ],
            excluded=[DraftExcluded(name="All Other Businesses", reason="residual", citations=[cite(136, 8)])],
        )


def run(doc):
    return finalise(StubExtractor().extract(doc, None, "Rolls-Royce Holdings plc"), Resolver(lambda sha: doc))


def test_quotes_are_cut_from_our_text_at_the_cited_lines(doc):
    ev = run(doc).units[0].evidence[0]
    assert ev.quote == PAGE_136[ev.char_start : ev.char_end]
    assert ev.citation.ref == "p136.L5" and ev.quote.startswith("Civil Aerospace development")


def test_bad_pointers_are_dropped_and_flagged_never_guessed(doc):
    result = run(doc)
    defence = next(u for u in result.units if u.name == "Defence")
    assert [e.citation.ref for e in defence.evidence] == ["p136.L6"]
    assert any(f.startswith("bad_citation:Defence") for f in result.flags)


def test_unit_without_valid_evidence_never_reaches_the_result(doc):
    result = run(doc)
    assert [u.name for u in result.units] == ["Civil Aerospace", "Defence"]
    assert "rejected_unit_no_evidence:Space Tourism" in result.flags
    assert result.excluded[0].evidence[0].display_quote.startswith("included in 'All Other Businesses'")


def test_extractors_are_picked_by_name():
    registry.register("stub")(lambda **_: StubExtractor())
    assert isinstance(registry.build("stub"), UnitExtractor)
    with pytest.raises(KeyError):
        registry.build("crystal-ball")
