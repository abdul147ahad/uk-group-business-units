import pytest
from pydantic import ValidationError

from tests.conftest import PAGE_136, SHA
from ukunits.domain.evidence import Citation
from ukunits.evidence.resolver import CitationError, Resolver


def resolver(doc):
    return Resolver(lambda sha: doc if sha == doc.doc_sha256 else None)


def test_quote_is_an_exact_slice_of_the_cited_lines(doc):
    ev = resolver(doc).resolve(Citation(doc_sha256=SHA, page=136, first_line=5, last_line=5))
    assert ev.quote == PAGE_136[ev.char_start : ev.char_end]
    assert ev.quote.startswith("Civil Aerospace development")
    assert ev.citation.page == 136 and ev.page_text_sha1 == doc.pages[136].sha1


def test_multi_line_quote_and_display_form(doc):
    ev = resolver(doc).resolve(Citation(doc_sha256=SHA, page=136, first_line=3, last_line=4))
    assert "\n" in ev.quote
    assert ev.display_quote.endswith("The Group's three divisions are set out below.")


@pytest.mark.parametrize(
    "page,first,last,why",
    [(136, 8, 9, "lines past the end"), (999, 1, 1, "page not held"), (137, 3, 3, "line not on that page")],
)
def test_citations_to_text_we_do_not_hold_are_refused(doc, page, first, last, why):
    with pytest.raises(CitationError):
        resolver(doc).resolve(Citation(doc_sha256=SHA, page=page, first_line=first, last_line=last))


def test_unknown_document_refused(doc):
    with pytest.raises(CitationError):
        resolver(doc).resolve(Citation(doc_sha256="b" * 64, page=136, first_line=1, last_line=1))


def test_citation_model_rejects_impossible_ranges():
    with pytest.raises(ValidationError):
        Citation(doc_sha256=SHA, page=136, first_line=5, last_line=4)
    with pytest.raises(ValidationError):
        Citation(doc_sha256=SHA, page=136, first_line=1, last_line=20)  # a passage, not a page


def test_verify_catches_edited_quote_and_changed_page(doc):
    r = resolver(doc)
    ev = r.resolve(Citation(doc_sha256=SHA, page=136, first_line=5, last_line=5))
    r.verify(ev)  # untouched: fine
    tampered = ev.model_copy(update={"quote": ev.quote.replace("commercial", "civil")})
    with pytest.raises(CitationError):
        r.verify(tampered)
    moved = ev.model_copy(update={"page_text_sha1": "0" * 40})
    with pytest.raises(CitationError):
        r.verify(moved)


def test_layout_reading_is_cited_and_resolved_separately(doc):
    from ukunits.domain.documents import PageText

    layout_text = "Note 2 Segmental reporting\nUK & ROI\nBooker\nCentral Europe"
    d = doc.model_copy(update={"layout_pages": {136: PageText(page=136, text=layout_text, method="layout")}})
    ev = resolver(d).resolve(Citation(doc_sha256=SHA, page=136, first_line=3, last_line=3, source="layout"))
    assert ev.quote == "Booker" and ev.citation.ref == "p136.L3 (layout)"
    assert ev.page_text_sha1 == d.layout_pages[136].sha1
    primary = resolver(d).resolve(Citation(doc_sha256=SHA, page=136, first_line=3, last_line=3))
    assert primary.quote != ev.quote  # same page and line, other reading
    with pytest.raises(CitationError):
        resolver(d).resolve(Citation(doc_sha256=SHA, page=137, first_line=1, last_line=1, source="layout"))
