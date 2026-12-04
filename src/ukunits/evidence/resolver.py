"""The one place where a Citation becomes quote text.

`resolve` slices the stored page text at the cited lines' exact offsets, so the quote
is a byte-for-byte copy of our page text and the page number is the page it was cut
from. `verify` re-resolves stored Evidence and checks text and fingerprint, catching
tampering or drift (e.g. the page was re-OCR'd since the evidence was made).
"""

from __future__ import annotations

from collections.abc import Callable

from ..domain.documents import DocumentText
from ..domain.evidence import MAX_QUOTE_CHARS, Citation, Evidence
from .lines import PageLines


class CitationError(ValueError):
    """The citation does not point at real text we hold."""


class Resolver:
    def __init__(self, load_document: Callable[[str], DocumentText | None]):
        """`load_document(doc_sha256)` supplies page text; injected so storage can change freely."""
        self._load = load_document
        self._docs: dict[str, DocumentText | None] = {}
        self._lines: dict[tuple[str, int, str], PageLines] = {}

    def _page_lines(self, doc_sha256: str, page: int, source: str) -> tuple[PageLines, str]:
        if doc_sha256 not in self._docs:
            self._docs[doc_sha256] = self._load(doc_sha256)
        doc = self._docs[doc_sha256]
        if doc is None:
            raise CitationError(f"unknown document {doc_sha256[:12]}")
        text = doc.page_text(page, source)
        if text is None:
            raise CitationError(f"page {page} ({source} reading) not in document {doc_sha256[:12]}")
        key = (doc_sha256, page, source)
        if key not in self._lines:
            self._lines[key] = PageLines(text.text)
        return self._lines[key], text.sha1

    def resolve(self, citation: Citation) -> Evidence:
        lines, page_sha1 = self._page_lines(citation.doc_sha256, citation.page, citation.source)
        try:
            start, end = lines.span(citation.first_line, citation.last_line)
        except IndexError as e:
            raise CitationError(f"{citation.ref}: {e}") from None
        if end - start > MAX_QUOTE_CHARS:
            raise CitationError(f"{citation.ref}: passage longer than {MAX_QUOTE_CHARS} characters")
        return Evidence(
            citation=citation,
            quote=lines.text[start:end],
            char_start=start,
            char_end=end,
            page_text_sha1=page_sha1,
        )

    def verify(self, evidence: Evidence) -> None:
        """Raise CitationError unless the evidence still matches our page text exactly."""
        fresh = self.resolve(evidence.citation)
        if fresh.page_text_sha1 != evidence.page_text_sha1:
            raise CitationError(f"{evidence.citation.ref}: page text changed since this evidence was made")
        if fresh.quote != evidence.quote or (fresh.char_start, fresh.char_end) != (
            evidence.char_start,
            evidence.char_end,
        ):
            raise CitationError(f"{evidence.citation.ref}: quote does not match the cited lines")
