"""Companies House REST + Document API client (network only, no business logic).

- Every API call goes through the shared rate limiter; 429/5xx retry with backoff.
- Document content: the API answers with a 302 to a pre-signed storage URL. We follow
  it with a separate client that carries no credentials, so the key never leaves
  Companies House hosts.
- Downloads stream to a temp file with a size cap and are hashed on the fly.
"""

from __future__ import annotations

import hashlib
import os
import tempfile
import time
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

import httpx

from .ratelimit import RateLimiter

API = "https://api.company-information.service.gov.uk"
USER_AGENT = "uk-group-business-units/0.1 (research pipeline)"
REDIRECTS = {301, 302, 303, 307, 308}


class DownloadRejected(Exception):
    pass


@dataclass(frozen=True)
class Download:
    path: Path
    sha256: str
    size: int
    content_type: str


class CompaniesHouse:
    def __init__(self, api_key: str, limiter: RateLimiter, max_retries: int = 5):
        if not api_key:
            raise ValueError("Companies House API key is empty (set CH_API_KEY in .env)")
        self._limiter = limiter
        self._max_retries = max_retries
        self.api_calls = 0
        self._api = httpx.Client(
            auth=(api_key, ""),
            timeout=httpx.Timeout(60.0, connect=15.0),
            headers={"User-Agent": USER_AGENT},
            follow_redirects=False,
        )
        self._storage = httpx.Client(  # no credentials: pre-signed URLs only
            timeout=httpx.Timeout(300.0, connect=15.0),
            headers={"User-Agent": USER_AGENT},
            follow_redirects=True,
        )

    def _get(self, url: str, params: dict | None = None, accept: str = "application/json") -> httpx.Response:
        delay = 2.0
        for attempt in range(self._max_retries + 1):
            self._limiter.wait()
            self.api_calls += 1
            try:
                r = self._api.get(url, params=params, headers={"Accept": accept})
            except httpx.TransportError:
                if attempt == self._max_retries:
                    raise
            else:
                if r.status_code != 429 and r.status_code < 500:
                    return r
                if attempt == self._max_retries:
                    r.raise_for_status()
                retry_after = r.headers.get("Retry-After", "")
                if retry_after.isdigit():
                    delay = float(retry_after)
            time.sleep(delay)
            delay *= 2
        raise AssertionError("unreachable")

    def get_json(self, path_or_url: str, params: dict | None = None) -> dict | None:
        url = path_or_url if path_or_url.startswith("https://") else API + path_or_url
        r = self._get(url, params)
        if r.status_code == 404:
            return None
        r.raise_for_status()
        return r.json()

    def company(self, number: str) -> dict | None:
        return self.get_json(f"/company/{number}")

    def psc(self, number: str) -> dict | None:
        return self.get_json(f"/company/{number}/persons-with-significant-control", {"items_per_page": 100})

    def filing_history(self, number: str, category: str = "accounts") -> list[dict]:
        items: list[dict] = []
        while True:
            page = self.get_json(
                f"/company/{number}/filing-history",
                {"category": category, "items_per_page": 100, "start_index": len(items)},
            )
            batch = (page or {}).get("items", [])
            items.extend(batch)
            if not batch or len(items) >= page.get("total_count", 0):
                return items

    def document_metadata(self, metadata_url: str) -> dict | None:
        return self.get_json(metadata_url)

    def download(self, metadata_url: str, accept: str, dest: Path, max_bytes: int) -> Download:
        r = self._get(metadata_url.rstrip("/") + "/content", accept=accept)
        if r.status_code in REDIRECTS:
            target = r.headers["Location"]
            if not target.startswith("https://"):
                raise DownloadRejected("non-https redirect")
            with self._storage.stream("GET", target) as s:
                s.raise_for_status()
                return _write_capped(s.iter_bytes(1 << 20), dest, max_bytes, s.headers.get("Content-Type", ""))
        r.raise_for_status()
        return _write_capped([r.content], dest, max_bytes, r.headers.get("Content-Type", ""))


def _write_capped(chunks: Iterable[bytes], dest: Path, max_bytes: int, content_type: str) -> Download:
    """Stream to a temp file in dest's folder, enforce the cap, then rename atomically."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    digest, size = hashlib.sha256(), 0
    fd, tmp = tempfile.mkstemp(dir=dest.parent, prefix=".part-")
    try:
        with os.fdopen(fd, "wb") as fh:
            for chunk in chunks:
                size += len(chunk)
                if size > max_bytes:
                    raise DownloadRejected(f"larger than {max_bytes} bytes")
                digest.update(chunk)
                fh.write(chunk)
        os.replace(tmp, dest)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
    return Download(dest, digest.hexdigest(), size, content_type)
