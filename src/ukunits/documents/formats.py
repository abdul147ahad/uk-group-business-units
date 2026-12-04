"""Which reader a document needs: iXBRL parser, PDF text layer, or OCR.

A text PDF carries real characters; a scanned PDF is page images that need OCR.
We ask pdfium for each page's text and count non-space characters.
"""

from __future__ import annotations

import re
from pathlib import Path

import pypdfium2 as pdfium

TEXT_PAGE_MIN_CHARS = 40  # below this a page is treated as image-only
TEXT_PDF_RATIO = 0.8  # share of text pages needed to call the whole file a text PDF
IX_NAMESPACE = b"http://www.xbrl.org/2013/inlineXBRL"


def page_text_chars(path: Path) -> list[int]:
    """Non-space characters in each page's text layer (0 for image-only pages)."""
    pdf = pdfium.PdfDocument(str(path))
    try:
        counts = []
        for page in pdf:
            textpage = page.get_textpage()
            counts.append(len(re.sub(r"\s", "", textpage.get_text_range())))
            textpage.close()
            page.close()
        return counts
    finally:
        pdf.close()


def pdf_producer(path: Path) -> str | None:
    """The software that wrote the PDF, e.g. 'go-tiff2pdf' for Companies House page images."""
    pdf = pdfium.PdfDocument(str(path))
    try:
        meta = pdf.get_metadata_dict()
    finally:
        pdf.close()
    return meta.get("Producer") or meta.get("Creator") or None


def classify_pdf(path: Path) -> dict:
    chars = page_text_chars(path)
    n = len(chars)
    text_pages = sum(c >= TEXT_PAGE_MIN_CHARS for c in chars)
    ratio = text_pages / n if n else 0.0
    if ratio >= TEXT_PDF_RATIO:
        fmt = "text_pdf"
    elif ratio <= 1 - TEXT_PDF_RATIO:
        fmt = "scanned_pdf"
    else:
        fmt = "mixed_pdf"
    return {
        "format": fmt,
        "pages": n,
        "text_pages": text_pages,
        "median_chars_per_page": sorted(chars)[n // 2] if n else 0,
        "producer": pdf_producer(path),
    }


def classify_xhtml(path: Path) -> dict:
    return {"format": "ixbrl" if IX_NAMESPACE in path.read_bytes() else "xhtml_not_ixbrl"}


def classify_zip(path: Path) -> dict:
    from .package import scan

    member = scan(path)["report_member"]
    return {"format": "ixbrl" if member else "zip_without_ixbrl", "package": "zip", "report_member": member}


CLASSIFIERS = {"pdf": classify_pdf, "xhtml": classify_xhtml, "zip": classify_zip}


def classify(path: Path, kind: str) -> dict:
    return CLASSIFIERS[kind](path)
