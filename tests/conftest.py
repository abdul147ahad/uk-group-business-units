import pytest

from ukunits.domain.documents import DocumentText, PageText

SHA = "a" * 64
PAGE_136 = (
    "NOTES TO THE CONSOLIDATED FINANCIAL STATEMENTS\n\n"
    "2 Segmental analysis\n\n"
    "The analysis by segment is presented in accordance with IFRS 8. The Group's\n"
    "three divisions are set out below.\n"
    "Civil Aerospace development, manufacture, marketing and sales of commercial aero engines "
    "and aftermarket services\n"
    "Defence development, manufacture, marketing and sales of military aero engines, naval engines\n"
    "Power Systems development, manufacture, marketing and sales of integrated solutions "
    "for onsite power and propulsors\n\n"
    "included in 'All Other Businesses', which also includes the trading results of the UK Civil Nuclear business."
)


@pytest.fixture
def doc() -> DocumentText:
    return DocumentText(
        doc_sha256=SHA,
        filer_company_number="07524813",
        source_path="data/raw/07524813/x.pdf",
        made_up_date="2025-12-31",
        role="latest",
        pages={
            136: PageText(page=136, text=PAGE_136, method="ocr", mean_conf=95.0),
            137: PageText(page=137, text="Underlying results\nThe Group presents ...", method="ocr", mean_conf=94.0),
        },
    )
