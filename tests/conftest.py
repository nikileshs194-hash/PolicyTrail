"""Shared test helpers: synthetic speech PDFs, a fake website, and engine factories."""

from __future__ import annotations

import os
import re
from datetime import date
from pathlib import Path

os.environ["POLICYTRAIL_NO_PREWARM"] = "1"  # tests must compute answers, not read the saved ones

import pymupdf
import pytest
import responses

from policytrail.settings import load_settings
from policytrail.sync.engine import SyncEngine
from policytrail.sync.http import PoliteClient
from policytrail.sync.manifest import BASE, Manifest, Speech, save_manifest

CLOCK = "2026-12-08T00:00:00+05:30"
SPEECH_URL = f"{BASE}/doc/bspeech/bs2025_26.pdf"
FOLDER_URL = f"{BASE}/budget2025-26/doc/budget_speech.pdf"


def make_pdf(
    path: Path,
    title: str = "BUDGET 2025-2026",
    presented: str = "February 1, 2025",
    pages: int = 4,
    salt: str = "a",
) -> bytes:
    """A small but valid speech-like PDF: title page + body pages. ``salt`` changes the bytes."""
    doc = pymupdf.open()
    p = doc.new_page()
    p.insert_text((72, 200), "GOVERNMENT OF INDIA", fontsize=11)
    p.insert_text((72, 300), title, fontsize=18)
    p.insert_text((72, 600), presented, fontsize=14)
    for n in range(2, pages + 1):
        page = doc.new_page()
        page.insert_text((300, 60), str(n - 1), fontsize=12)  # page number at the top
        for i in range(45):
            page.insert_text((72, 110 + 14 * i), f"{salt} line {i} of page {n} talks about budget "
                             f"policy and schemes for farmers", fontsize=10)
    doc.save(path)
    doc.close()
    return path.read_bytes()


@pytest.fixture
def cfg():
    s = load_settings()
    s.ingestion.min_bytes = 300
    s.ingestion.min_pages = 3
    s.ingestion.min_text_chars = 800
    s.sync.request_delay_seconds = 0
    return s


class FakeSite:
    """Answers every HEAD/GET from a routing table; anything not listed is 404."""

    def __init__(self) -> None:
        self.routes: dict[str, tuple[int, dict, bytes]] = {}
        self.calls: list[tuple[str, str]] = []

    def set(self, url: str, body: bytes = b"", status: int = 200,
            ctype: str = "application/pdf", **headers: str) -> None:
        h = {"Content-Type": ctype, "Content-Length": str(len(body)), **headers}
        self.routes[url] = (status, h, body)

    def set_pages(self, links_on_archive: str = "") -> None:
        self.set(f"{BASE}/index.php", b"<html><body>home</body></html>", ctype="text/html")
        self.set(f"{BASE}/bspeech.php", f"<html><body>{links_on_archive}</body></html>".encode(),
                 ctype="text/html")

    def remove(self, url: str) -> None:
        self.routes.pop(url, None)

    def gets(self, url: str) -> int:
        return sum(1 for m, u in self.calls if m == "GET" and u == url)

    def callback(self, request):
        self.calls.append((request.method, request.url))
        status, headers, body = self.routes.get(request.url, (404, {"Content-Type": "text/html"}, b""))
        return status, headers, (b"" if request.method == "HEAD" else body)


@pytest.fixture
def site():
    with responses.RequestsMock(assert_all_requests_are_fired=False) as rsps:
        s = FakeSite()
        for method in (responses.HEAD, responses.GET):
            rsps.add_callback(method, re.compile(r".*"), callback=s.callback)
        s.set_pages()
        yield s


def one_speech_manifest() -> Manifest:
    return Manifest(speeches=[Speech(
        speech_id="2025-26", label="Budget 2025-26", kind="full", fiscal_year="2025-26",
        date_presented=date(2025, 2, 1), order=1, known_urls=[SPEECH_URL],
    )])


@pytest.fixture
def make_engine(tmp_path, cfg):
    def factory(manifest: Manifest | None = None):
        data = tmp_path / "data"
        (data / "staging").mkdir(parents=True, exist_ok=True)
        save_manifest(manifest or one_speech_manifest(), data)
        client = PoliteClient(cfg.sync.user_agent, 0, 3, sleep=lambda s: None)
        return SyncEngine(data, cfg, client, clock=lambda: CLOCK), data

    return factory
