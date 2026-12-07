"""Find candidate speech PDFs on the official site.

The official site has broken archive links and moves the current speech each year (PS F2, F3),
so discovery never trusts one page: home page + archive page + known URLs + per-year folder.
Only links that look like a speech PDF are kept; other budget documents (Highlights,
Implementation of Budget Announcements, Finance Bill ...) are never candidates (PS F5, F6).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from html.parser import HTMLParser
from urllib.parse import urljoin, urlparse

from .manifest import fy_next

_SPEECH = re.compile(r"(bspeech|budget_speech)", re.IGNORECASE)
_YEAR = re.compile(r"(?<!\d)(20\d{2})[-_/]?(\d{2})(?!\d)")


@dataclass(frozen=True)
class Link:
    url: str
    text: str


class _LinkParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.links: list[tuple[str, str]] = []
        self._href: str | None = None
        self._text: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            self._href = dict(attrs).get("href")
            self._text = []

    def handle_data(self, data):
        if self._href is not None:
            self._text.append(data)

    def handle_endtag(self, tag):
        if tag == "a" and self._href is not None:
            self.links.append((self._href, " ".join("".join(self._text).split())))
            self._href = None


def extract_links(html: str, base_url: str) -> list[Link]:
    p = _LinkParser()
    p.feed(html)
    out: list[Link] = []
    for href, text in p.links:
        if not href or href.startswith(("#", "javascript:", "mailto:")):
            continue
        out.append(Link(urljoin(base_url, href.strip()), text))
    return out


def speech_pdf_links(links: list[Link]) -> list[Link]:
    """Keep only links to PDFs whose path looks like a budget speech. Word files etc. are dropped."""
    seen: set[str] = set()
    keep: list[Link] = []
    for link in links:
        path = urlparse(link.url).path
        if not path.lower().endswith(".pdf") or not _SPEECH.search(path):
            continue
        if link.url not in seen:
            seen.add(link.url)
            keep.append(link)
    return keep


def extract_year_start(url: str, text: str = "") -> int | None:
    """Start year of the fiscal year named in a link, e.g. bs202223 / bs2024_25(I) / budget2023-24."""
    for blob in (urlparse(url).path, text):
        m = _YEAR.search(blob)
        if m:
            return int(m.group(1))
    return None


def year_folder_url(base_url: str, pattern: str, fy: str) -> str:
    return f"{base_url.rstrip('/')}/{pattern.format(fy=fy)}"


def next_fiscal_year(fy: str) -> str:
    return fy_next(fy)
