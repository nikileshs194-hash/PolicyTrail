"""Clean visual lines: drop page numbers and running headers/footers, repair encodings, and
re-join words hyphenated across line breaks.

Original wording is preserved. In particular rupee amounts are NOT rewritten here (quotes must
match the speech exactly); ``normalise_currency`` is provided for *search-time* normalisation.
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field

from .parse import RawLine

TOP_MARGIN = 0.15  # fraction of page height
BOTTOM_MARGIN = 0.10
HEADER_ZONE = 0.12
FOOTER_ZONE = 0.08

_PAGE_NO = re.compile(r"^(?:page\s*)?[-–—]?\s*\d{1,3}\s*[-–—]?$", re.IGNORECASE)
_PUA_MAP = {"": "•", "": "▪", "": "•", "": "•"}
_INVISIBLE = dict.fromkeys(map(ord, "­\u200b‌‍⁠﻿"))
_HYPHENS = ("-", "‐")
_BACKTICK_RUPEE = re.compile(r"(?<![A-Za-z])`(?![A-Za-z])")
_ORDINAL = re.compile(r"(?<![\d.,])(\d{1,3}) (st|nd|rd|th)\b")
_WORD = re.compile(r"[A-Za-z]+")
_COMPOUND = re.compile(r"[A-Za-z]+-[A-Za-z]+")


@dataclass
class CleanLine:
    page: int
    page_end: int
    y: float
    x0: float
    size: float
    bold: bool
    lead_bold: bool
    text: str


@dataclass
class CleanStats:
    raw_lines: int = 0
    clean_lines: int = 0
    page_numbers_removed: int = 0
    header_footer_removed: int = 0
    hyphen_joined: int = 0
    hyphen_kept: int = 0
    private_use_mapped: int = 0
    private_use_dropped: int = 0
    empty_removed: int = 0
    dangling_hyphens: int = 0
    rupee_glyphs_repaired: int = 0
    ordinals_joined: int = 0
    header_footer_patterns: list[str] = field(default_factory=list)
    join_examples: list[str] = field(default_factory=list)


def normalise_text(text: str, stats: CleanStats | None = None) -> str:
    """Unicode-normalise one line: ligatures, nbsp, soft hyphens, bullet glyphs, spacing."""
    out = []
    for ch in text:
        if ch in _PUA_MAP:
            out.append(_PUA_MAP[ch])
            if stats:
                stats.private_use_mapped += 1
        elif 0xE000 <= ord(ch) <= 0xF8FF:
            if stats:
                stats.private_use_dropped += 1
        else:
            out.append(ch)
    text = unicodedata.normalize("NFKC", "".join(out)).translate(_INVISIBLE)
    # Older speeches encode the rupee sign as a backtick ("` 30,000", "( ` crore)"); the page shows
    # the rupee sign. A backtick is never used as a quote mark in these texts (they use curly
    # quotes), so a backtick not glued to letters is repaired.
    text, n = _BACKTICK_RUPEE.subn("₹", text)
    if stats and n:
        stats.rupee_glyphs_repaired += n
    text = " ".join(text.split())
    # Superscript ordinals are separate text objects: "1 st April", "75 th year" -> "1st", "75th"
    text, n = _ORDINAL.subn(r"\1\2", text)
    if stats and n:
        stats.ordinals_joined += n
    return text


def normalise_currency(text: str) -> str:
    """For SEARCH only: map rupee spellings to one token. Never applied to stored text."""
    text = text.replace("₹", "Rs ")
    return " ".join(re.sub(r"\bRs\.?\s*", "Rs ", text).split())


def _shape(text: str) -> str:
    """Pattern used to spot running headers: digits collapsed, case ignored."""
    return re.sub(r"\d+", "#", text.lower())


def _in_margin(line: RawLine, top: float, bottom: float) -> bool:
    return line.y < line.page_height * top or line.y > line.page_height * (1 - bottom)


def clean_lines(raw: list[RawLine], page_count: int, header_ratio: float = 0.5) -> tuple[
    list[CleanLine], CleanStats
]:
    stats = CleanStats(raw_lines=len(raw))

    # 1) normalise text, drop empties
    lines: list[tuple[RawLine, str]] = []
    for rl in raw:
        t = normalise_text(rl.text, stats)
        if not t:
            stats.empty_removed += 1
            continue
        lines.append((rl, t))

    # 2) page-number lines (a lone number in the margin; "4." with a full stop is a paragraph no.)
    kept: list[tuple[RawLine, str]] = []
    for rl, t in lines:
        if _in_margin(rl, TOP_MARGIN, BOTTOM_MARGIN) and _PAGE_NO.match(t):
            stats.page_numbers_removed += 1
            continue
        kept.append((rl, t))

    # 3) running headers/footers: same shape in the header/footer zone on >= ratio of pages
    pages_with_text = len({rl.page for rl, _ in kept}) or 1
    seen_on: dict[str, set[int]] = {}
    for rl, t in kept:
        if _in_margin(rl, HEADER_ZONE, FOOTER_ZONE):
            seen_on.setdefault(_shape(t), set()).add(rl.page)
    repeated = {
        shape for shape, pgs in seen_on.items()
        if len(pgs) >= 4 and len(pgs) / pages_with_text >= header_ratio and len(shape) >= 3
    }
    stats.header_footer_patterns = sorted(repeated)
    kept2: list[tuple[RawLine, str]] = []
    for rl, t in kept:
        if repeated and _in_margin(rl, HEADER_ZONE, FOOTER_ZONE) and _shape(t) in repeated:
            stats.header_footer_removed += 1
            continue
        kept2.append((rl, t))

    cl = [
        CleanLine(rl.page, rl.page, rl.y, rl.x0, rl.size, rl.bold, rl.lead_bold, t)
        for rl, t in kept2
    ]

    # 4) hyphenation across line breaks
    _rejoin_hyphens(cl, stats)
    cl = [c for c in cl if c.text]

    stats.clean_lines = len(cl)
    stats.dangling_hyphens = sum(1 for c in cl if c.text.endswith(_HYPHENS))
    return cl, stats


def _vocabulary(lines: list[CleanLine]) -> tuple[set[str], set[str]]:
    """Words seen in the speech: plain words, and hyphenated compounds written on one line."""
    plain: Counter[str] = Counter()
    compounds: set[str] = set()
    for c in lines:
        for w in _WORD.findall(c.text):
            plain[w.lower()] += 1
        for comp in _COMPOUND.findall(c.text):
            compounds.add(comp.lower())
    return set(plain), compounds


def _rejoin_hyphens(lines: list[CleanLine], stats: CleanStats) -> None:
    """Repair a hyphen at the end of a line by moving the first word of the next line up.

    * lower-case continuation ('large-' + 'scale'): these PDFs break lines only at spaces or at a
      hyphen that is already in the text, so the hyphen is KEPT ('large-scale') - what the page
      shows. It is dropped only when the speech itself has the joined word and never the
      hyphenated form ('agri-' + 'culture' with 'agriculture' elsewhere).
    * upper-case continuation ('North-' + 'East'): a compound, hyphen kept.
    * digit continuation ('2021-' + '22'): a range, hyphen kept.
    Otherwise nothing is joined (e.g. 'Rs. 1000/-', 'namely: -').
    """
    plain, compounds = _vocabulary(lines)

    def move_up(cur: CleanLine, nxt: CleanLine, token: str, rest: str, keep: bool) -> None:
        before = cur.text[-25:]
        cur.text = (cur.text if keep else cur.text[:-1]) + token
        nxt.text = rest.strip()
        cur.page_end = nxt.page
        if keep:
            stats.hyphen_kept += 1
        else:
            stats.hyphen_joined += 1
        if len(stats.join_examples) < 6:
            stats.join_examples.append(f"...{before} | {token} -> ...{cur.text[-25:]}")

    for i in range(len(lines) - 1):
        cur, nxt = lines[i], lines[i + 1]
        if not cur.text.endswith(_HYPHENS) or len(cur.text) < 2 or not nxt.text:
            continue
        prev_ch, first = cur.text[-2], nxt.text[0]
        token, _, rest = nxt.text.partition(" ")
        if prev_ch.isalpha() and first.islower():
            frag_m = _WORD.match(token)
            words = _WORD.findall(cur.text[:-1])
            if not frag_m or not words:
                continue
            left, frag = words[-1], frag_m.group(0)
            drop = (f"{left}{frag}".lower() in plain
                    and f"{left}-{frag}".lower() not in compounds)
            move_up(cur, nxt, token, rest, keep=not drop)
        elif prev_ch.isalpha() and first.isupper() and _WORD.match(token) or prev_ch.isdigit() and first.isdigit():
            move_up(cur, nxt, token, rest, keep=True)
