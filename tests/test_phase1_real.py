"""Phase 1 exit criteria checked against the six REAL official PDFs (skipped if absent)."""

from __future__ import annotations

import hashlib
import json
import re

import pytest

from policytrail.ingest.clean import TOP_MARGIN, clean_lines
from policytrail.ingest.parse import parse_pdf
from policytrail.settings import DATA_DIR
from policytrail.sync.manifest import active_file, load_manifest, seed_manifest

M = load_manifest(DATA_DIR)
HAVE = bool(M.files) and all((DATA_DIR / f.path).exists() for f in M.files)
pytestmark = pytest.mark.skipif(not HAVE, reason="real PDFs not imported (policytrail sync --import-local)")

# Section 0.5 of problem statement.md
INVENTORY = {s.speech_id: s.inventory_sha256 for s in seed_manifest().speeches}


def test_six_speeches_active_and_hashes_match_inventory():
    assert len(M.speeches) == 6
    for s in M.speeches:
        rec = active_file(M, s.speech_id)
        assert rec is not None, s.speech_id
        actual = hashlib.sha256((DATA_DIR / rec.path).read_bytes()).hexdigest()
        assert actual == rec.sha256 == INVENTORY[s.speech_id] == s.active_sha256


def test_manifest_matches_the_inventory_page_counts_and_sizes():
    pages = {"2022-23": 38, "2023-24": 58, "2024-25-interim": 32, "2024-25": 62,
             "2025-26": 60, "2026-27": 65}
    for sid, n in pages.items():
        assert active_file(M, sid).pages == n


@pytest.mark.parametrize("speech", [s.speech_id for s in M.speeches])
def test_clean_text_has_no_page_numbers_or_repeated_headers(speech):
    rec = active_file(M, speech)
    raw, pages = parse_pdf(DATA_DIR / rec.path)
    lines, _ = clean_lines(raw, pages)
    page_h = {r.page: r.page_height for r in raw}
    for c in lines:
        in_margin = c.y < page_h[c.page] * TOP_MARGIN or c.y > page_h[c.page] * 0.9
        assert not (in_margin and re.fullmatch(r"\d{1,3}", c.text)), (c.page, c.text)
    # no line shape repeats in the header/footer zone on half of the pages
    zone: dict[str, set[int]] = {}
    for c in lines:
        if c.y < page_h[c.page] * 0.12 or c.y > page_h[c.page] * 0.92:
            zone.setdefault(re.sub(r"\d+", "#", c.text.lower()), set()).add(c.page)
    assert all(len(p) / pages < 0.5 for p in zone.values())


@pytest.mark.parametrize("speech", [s.speech_id for s in M.speeches])
def test_no_private_use_or_backtick_artifacts_and_numbering_is_visible(speech):
    f = DATA_DIR / "processed" / f"{speech}.lines.jsonl"
    if not f.exists():
        pytest.skip("run `policytrail ingest` first")
    rows = [json.loads(x) for x in f.read_text(encoding="utf-8").splitlines()]
    text = "\n".join(r["text"] for r in rows)
    assert not [c for c in text if 0xE000 <= ord(c) <= 0xF8FF]
    assert not re.search(r"(?<![A-Za-z])`(?![A-Za-z])", text)
    # Phase 2 depends on this: the highest paragraph number is visible at a line start
    nums = [int(m.group(1)) for r in rows if (m := re.match(r"^(\d{1,3})\.\s", r["text"]))]
    expected = {"2022-23": 157, "2023-24": 155, "2024-25-interim": 97, "2024-25": 165,
                "2025-26": 161, "2026-27": 177}[speech]
    assert max(nums) == expected


def test_cleaning_is_deterministic_on_real_data():
    rec = active_file(M, "2024-25-interim")
    raw, pages = parse_pdf(DATA_DIR / rec.path)
    a, _ = clean_lines(raw, pages)
    raw2, pages2 = parse_pdf(DATA_DIR / rec.path)
    b, _ = clean_lines(raw2, pages2)
    assert a == b
