"""Sentences for step D: the second reading where there is one, and no sentence glued to a table row or heading."""

from ukunits.domain.documents import DocumentText, PageText
from ukunits.evidence.resolver import Resolver
from ukunits.evidence.sentences import sentences

SHA = "c" * 64
# Tesseract runs two columns into one line; the second reading keeps them apart (Smiths p122)
PRIMARY = (
    "The segmental information of the Smiths Interconnect, Smiths Detection and certain Flex-Tek Operating profit\n"
    "is stated after charging the following items: general industrial discontinued operations is disclosed.\n"
)
LAYOUT = (
    "2. Segment information\n"
    "Turnover 2,106 10,315 6,516 32,743\n"
    "The segmental information of the Smiths Interconnect, Smiths Detection and certain Flex-Tek general "
    "industrial discontinued operations is disclosed in note 28.\n"
)


def doc() -> DocumentText:
    return DocumentText(doc_sha256=SHA, filer_company_number="1", source_path="x.pdf", made_up_date="2026-07-31",
                        role="latest", pages={1: PageText(page=1, text=PRIMARY, method="ocr")},
                        layout_pages={1: PageText(page=1, text=LAYOUT, method="layout")})  # fmt: skip


def test_tesseract_sentences_by_default():
    assert [s.source for s in sentences(doc())] == ["primary"]
    assert "Operating profit" in sentences(doc())[0].text


def test_second_reading_without_table_rows_or_headings_and_cited_in_that_reading():
    ss = sentences(doc(), second_reading=True, table_breaks=True)
    clean = next(s for s in ss if "discontinued" in s.text)
    assert clean.source == "layout"
    assert clean.text.startswith("The segmental information") and "Turnover" not in clean.text
    ev = Resolver(lambda sha: doc()).resolve(clean.citation())
    assert ev.quote.startswith("The segmental information") and ev.citation.source == "layout"


def test_table_rows_break_sentences_in_tesseract_text_too():
    text = (
        "Non-current assets 3,567 18,205 5,444 18,906\n"
        "(a) The 2024 comparatives have been restated to reflect the demerger of our Ice Cream business.\n"
    )
    d = DocumentText(doc_sha256=SHA, filer_company_number="1", source_path="x.pdf", made_up_date="2026-07-31",
                     role="latest", pages={1: PageText(page=1, method="ocr", text=text)})  # fmt: skip
    texts = [s.text for s in sentences(d, table_breaks=True)]
    assert any(t.startswith("(a) The 2024 comparatives") for t in texts)
