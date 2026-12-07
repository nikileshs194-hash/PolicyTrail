"""Polite HTTP client.

Rules (ARCH 4.7): honest user-agent, a pause between requests, retries with back-off for
timeouts and 5xx, and **HTTP 403 is respected** - it is raised immediately and never retried
or worked around.
"""

from __future__ import annotations

import hashlib
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import requests


class Forbidden(Exception):
    """The site refused us (HTTP 403). Never retried, never bypassed."""


class HttpFailure(Exception):
    """Network error or repeated 5xx after all retries."""


class TooLarge(Exception):
    """Download exceeded the configured size cap."""


@dataclass
class HeadInfo:
    url: str
    status: int
    content_type: str | None
    content_length: int | None
    last_modified: str | None
    etag: str | None


@dataclass
class Downloaded:
    sha256: str
    bytes: int
    content_type: str | None
    last_modified: str | None
    etag: str | None


class PoliteClient:
    def __init__(
        self,
        user_agent: str,
        delay_seconds: float = 2.0,
        max_retries: int = 3,
        timeout: float = 30.0,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        session: requests.Session | None = None,
    ) -> None:
        self.delay = delay_seconds
        self.max_retries = max_retries
        self.timeout = timeout
        self._sleep = sleep
        self._clock = clock
        self._last = None
        self.session = session or requests.Session()
        self.session.headers["User-Agent"] = user_agent
        self.requests_made = 0

    # ------------------------------------------------------------------ internals
    def _pause(self) -> None:
        if self._last is not None:
            wait = self.delay - (self._clock() - self._last)
            if wait > 0:
                self._sleep(wait)
        self._last = self._clock()

    def _request(self, method: str, url: str, **kw) -> requests.Response:
        last_error = "unknown"
        for attempt in range(self.max_retries + 1):
            self._pause()
            self.requests_made += 1
            try:
                resp = self.session.request(method, url, timeout=self.timeout, **kw)
            except (requests.Timeout, requests.ConnectionError) as exc:
                last_error = type(exc).__name__
            else:
                if resp.status_code == 403:
                    resp.close()
                    raise Forbidden(url)
                if resp.status_code < 500:
                    return resp
                last_error = f"HTTP {resp.status_code}"
                resp.close()
            if attempt < self.max_retries:
                self._sleep(2**attempt)  # 1s, 2s, 4s ...
        raise HttpFailure(f"{method} {url}: {last_error} after {self.max_retries + 1} attempts")

    # ----------------------------------------------------------------------- API
    def head(self, url: str) -> HeadInfo:
        resp = self._request("HEAD", url, allow_redirects=True)
        length = resp.headers.get("Content-Length")
        info = HeadInfo(
            url=url,
            status=resp.status_code,
            content_type=resp.headers.get("Content-Type"),
            content_length=int(length) if length and length.isdigit() else None,
            last_modified=resp.headers.get("Last-Modified"),
            etag=resp.headers.get("ETag"),
        )
        resp.close()
        return info

    def get_text(self, url: str) -> str:
        resp = self._request("GET", url, allow_redirects=True)
        if resp.status_code != 200:
            status = resp.status_code
            resp.close()
            raise HttpFailure(f"GET {url}: HTTP {status}")
        text = resp.text
        resp.close()
        return text

    def download(self, url: str, dest: Path, max_bytes: int) -> Downloaded:
        resp = self._request("GET", url, allow_redirects=True, stream=True)
        if resp.status_code != 200:
            status = resp.status_code
            resp.close()
            raise HttpFailure(f"GET {url}: HTTP {status}")
        sha = hashlib.sha256()
        total = 0
        dest.parent.mkdir(parents=True, exist_ok=True)
        try:
            with open(dest, "wb") as f:
                for chunk in resp.iter_content(65536):
                    total += len(chunk)
                    if total > max_bytes:
                        raise TooLarge(f"{url} exceeds {max_bytes} bytes")
                    sha.update(chunk)
                    f.write(chunk)
        except BaseException:
            dest.unlink(missing_ok=True)
            raise
        finally:
            resp.close()
        return Downloaded(
            sha256=sha.hexdigest(),
            bytes=total,
            content_type=resp.headers.get("Content-Type"),
            last_modified=resp.headers.get("Last-Modified"),
            etag=resp.headers.get("ETag"),
        )


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()
