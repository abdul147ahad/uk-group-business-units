"""Where Phase 2 stores page text, and how to load it back."""

from __future__ import annotations

import gzip
import json
from pathlib import Path


def text_path(text_dir: Path, filer_company_number: str, source_path: str) -> Path:
    """data/text/<filer>/<same stem as the raw document>.jsonl.gz"""
    return text_dir / filer_company_number / (Path(source_path).stem + ".jsonl.gz")


def load(path: Path) -> tuple[dict, dict[int, dict]]:
    """(header, {page number: page record})"""
    with gzip.open(path, "rt") as fh:
        header = json.loads(fh.readline())
        pages = {p["page"]: p for p in map(json.loads, fh)}
    return header, pages
