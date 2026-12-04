"""Filing packages (zip, e.g. an ESEF annual report): find the iXBRL report inside, safely.

The zip is untrusted. Nothing is extracted to disk and nothing is run: member names, sizes and counts are
checked first (no absolute or parent paths, a cap on members, on total size and on compression ratio), then
the one report member is read into memory and handed to the iXBRL reader like a plain .xhtml filing.
"""

from __future__ import annotations

import zipfile
from pathlib import Path, PurePosixPath

from .formats import IX_NAMESPACE

MAX_MEMBERS = 2000
MAX_TOTAL_BYTES = 500 * 1024 * 1024
MAX_RATIO = 100  # uncompressed / compressed, per member (zip bombs)
REPORT_SUFFIXES = (".xhtml", ".html", ".htm")


def scan(path: Path) -> dict:
    """Check the package's structure; raise ValueError if it is unsafe. Returns what a reviewer needs."""
    with zipfile.ZipFile(path) as zf:
        infos = zf.infolist()
        if len(infos) > MAX_MEMBERS:
            raise ValueError(f"zip has {len(infos)} members (max {MAX_MEMBERS})")
        total = sum(i.file_size for i in infos)
        if total > MAX_TOTAL_BYTES:
            raise ValueError(f"zip expands to {total} bytes (max {MAX_TOTAL_BYTES})")
        for i in infos:
            name = PurePosixPath(i.filename)
            if name.is_absolute() or ".." in name.parts:
                raise ValueError(f"unsafe member path {i.filename!r}")
            if i.compress_size and i.file_size / i.compress_size > MAX_RATIO:
                raise ValueError(f"member {i.filename!r} compression ratio too high")
        return {"members": len(infos), "uncompressed_bytes": total, "report_member": report_member(zf)}


def report_member(zf: zipfile.ZipFile) -> str | None:
    """The largest (x)html member that is inline XBRL: the annual report itself."""
    candidates = sorted((i for i in zf.infolist() if i.filename.lower().endswith(REPORT_SUFFIXES)),
                        key=lambda i: -i.file_size)  # fmt: skip
    for i in candidates:
        if IX_NAMESPACE in zf.read(i):
            return i.filename
    return None


def read_report(path: Path) -> bytes:
    """The report member's bytes (after `scan`). Raises ValueError if the package holds no iXBRL report."""
    scanned = scan(path)
    if not scanned["report_member"]:
        raise ValueError("zip holds no inline XBRL report")
    with zipfile.ZipFile(path) as zf:
        return zf.read(scanned["report_member"])
