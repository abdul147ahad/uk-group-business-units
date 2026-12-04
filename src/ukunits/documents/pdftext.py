"""Text from a PDF page's own text layer (for text PDFs, no OCR needed)."""

from __future__ import annotations

import re

import pypdfium2 as pdfium

MIN_CHARS = 40  # fewer non-space characters than this => treat the page as an image


def page_text(pdf: pdfium.PdfDocument, page: int) -> str:
    """Text layer of one page (1-based)."""
    p = pdf[page - 1]
    try:
        textpage = p.get_textpage()
        try:
            return textpage.get_text_range()
        finally:
            textpage.close()
    finally:
        p.close()


def has_text_layer(text: str) -> bool:
    return len(re.sub(r"\s", "", text)) >= MIN_CHARS
