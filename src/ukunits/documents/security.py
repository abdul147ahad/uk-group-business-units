"""Checks for untrusted files. Nothing here parses or renders content.

- `sniff` decides the real type from magic bytes, never from a URL, extension or
  declared Content-Type; `verify_type` rejects a mismatch.
- `scan_pdf` looks for PDF names that trigger actions (scripts, launching programs,
  embedded files). A name only counts when followed by a PDF delimiter, so random
  bytes inside compressed image data do not raise false alarms.
  Limitation: names inside compressed object streams are not visible to a byte scan.
  The real protection is that we never execute content: pdfium as shipped by
  pypdfium2 has no JavaScript/XFA engine, and parsing runs unprivileged in a container.
- `scan_xhtml` counts script tags and external references; XHTML is later parsed with
  network access and entity expansion disabled.
"""

from __future__ import annotations

import re
from pathlib import Path

PDF_ACTION_NAMES = ("JavaScript", "JS", "Launch", "EmbeddedFile", "OpenAction", "RichMedia", "XFA", "AA")
_PDF_NAME = re.compile(rb"/(" + b"|".join(n.encode() for n in PDF_ACTION_NAMES) + rb")(?=[\s/<>\[\]()])")


def sniff(path: Path) -> str:
    with path.open("rb") as fh:
        head = fh.read(2048)
    if head.startswith(b"%PDF-"):
        return "pdf"
    if head.startswith(b"PK\x03\x04"):
        return "zip"
    if head.lstrip(b"\xef\xbb\xbf \t\r\n").lower().startswith((b"<?xml", b"<html", b"<!doctype html")):
        return "xhtml"
    return "unknown"


def verify_type(path: Path, expected: str) -> None:
    kind = sniff(path)
    if kind != expected:
        raise ValueError(f"magic bytes say {kind!r}, expected {expected!r}")


def scan_pdf(path: Path) -> dict:
    raw = path.read_bytes()
    found: dict[str, int] = {}
    for m in _PDF_NAME.finditer(raw):
        name = m.group(1).decode()
        found[name] = found.get(name, 0) + 1
    return {"action_names": found, "encrypted": re.search(rb"/Encrypt(?=[\s/<\[])", raw) is not None}


def scan_xhtml(path: Path) -> dict:
    raw = path.read_bytes()
    return {
        "script_tags": len(re.findall(rb"<script\b", raw, flags=re.I)),
        "external_refs": len(re.findall(rb"(?:src|href)\s*=\s*[\"']https?://", raw, flags=re.I)),
    }


def scan_zip(path: Path) -> dict:
    """Package structure checks (documents/package.py), then the usual checks on the report inside."""
    from .package import read_report, scan

    found = scan(path)
    if found["report_member"]:
        raw = read_report(path)
        found |= {"script_tags": len(re.findall(rb"<script\b", raw, flags=re.I)),
                  "external_refs": len(re.findall(rb"(?:src|href)\s*=\s*[\"']https?://", raw, flags=re.I))}  # fmt: skip
    return found


SCANNERS = {"pdf": scan_pdf, "xhtml": scan_xhtml, "zip": scan_zip}


def check(path: Path, expected: str) -> dict:
    """Verify the type, then return the security scan for it."""
    verify_type(path, expected)
    return SCANNERS[expected](path)
