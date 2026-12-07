"""Phase 2 exit criteria checked against the six REAL speeches (skipped if not ingested)."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from policytrail.ingest.checks import check_speech
from policytrail.ingest.paragraphs import read_lines
from policytrail.ingest.segment import segment
from policytrail.settings import DATA_DIR, load_settings
from policytrail.sync.manifest import load_manifest

PROCESSED = DATA_DIR / "processed"
EXPECTED = {"2022-23": 157, "2023-24": 155, "2024-25-interim": 97, "2024-25": 165,
            "2025-26": 161, "2026-27": 177}
HAVE = (PROCESSED / "paragraphs.jsonl").exists() and all(
    (PROCESSED / f"{s}.lines.jsonl").exists() for s in EXPECTED)
pytestmark = pytest.mark.skipif(not HAVE, reason="run `policytrail ingest` first")


@pytest.fixture(scope="module")
def records():
    rows = [json.loads(x) for x in (PROCESSED / "paragraphs.jsonl").read_text(
        encoding="utf-8").splitlines()]
    by: dict[str, list[dict]] = {}
    for r in rows:
        by.setdefault(r["speech_id"], []).append(r)
    return by


def test_config_expected_counts_match_the_problem_statement():
    assert load_settings().ingestion.expected_paragraphs == EXPECTED


@pytest.mark.parametrize("speech,last", EXPECTED.items())
def test_every_paragraph_number_is_present_exactly_once(records, speech, last):
    nums = [r["para_no"] for r in records[speech]]
    assert nums == list(range(1, last + 1))


@pytest.mark.parametrize("speech,last", EXPECTED.items())
def test_structural_checks_pass_with_no_warnings(speech, last):
    res = segment(read_lines(PROCESSED / f"{speech}.lines.jsonl"))
    c = check_speech(res, last)
    assert c.ok, c.errors
    assert not [w for w in c.warnings if "annexure" not in w], c.warnings


@pytest.mark.parametrize("speech", EXPECTED)
def test_parts_are_ordered_and_both_present(records, speech):
    parts = [r["part"] for r in records[speech]]
    assert parts[0] == "A" and "B" in parts
    assert parts == sorted(parts)  # all A before all B


@pytest.mark.parametrize("speech", EXPECTED)
def test_no_annexure_table_text_in_paragraphs(records, speech):
    for r in records[speech]:
        assert not re.match(r"^\s*Annex", r["text"]), r["id"]
        assert len(r["text"]) < 3000, r["id"]  # a swallowed table would be huge
    last_page = max(r["page_end"] for r in records[speech])
    lines = read_lines(PROCESSED / f"{speech}.lines.jsonl")
    ann = [x for x in lines if x.bold and re.match(r"(?i)^annex", x.text)]
    if ann:  # body must end before the first annexure heading page
        assert last_page <= max(a.page for a in ann if a.page >= last_page - 1)


@pytest.mark.parametrize("speech", EXPECTED)
def test_paragraphs_crossing_a_page_are_single_records(records, speech):
    multi = [r for r in records[speech] if r["page_end"] > r["page_start"]]
    assert multi, "every speech has at least one paragraph that crosses a page"
    for r in multi:
        assert r["page_end"] - r["page_start"] <= 2
        assert r["text"] and "  " not in r["text"]


def test_schema_links_and_hashes(records):
    manifest = load_manifest(DATA_DIR)
    labels = {s.speech_id: s.label for s in manifest.speeches}
    for speech, rows in records.items():
        for i, r in enumerate(rows):
            assert r["id"] == f"{speech}_p{r['para_no']:03d}"
            assert r["label"] == labels[speech]
            assert r["prev_id"] == (rows[i - 1]["id"] if i else None)
            assert r["next_id"] == (rows[i + 1]["id"] if i < len(rows) - 1 else None)
            assert r["context_text"].startswith(f"{r['label']} | Part {r['part']} | ")
            assert r["context_text"].endswith(f"Para {r['para_no']} | {r['text']}")
            assert re.fullmatch(r"[0-9a-f]{64}", r["text_hash"])
            assert r["page_start"] <= r["page_end"]
        assert len({r["text_hash"] for r in rows}) == len(rows)  # no duplicated paragraph


def test_known_paragraphs_match_the_pdf(records):
    """Spot checks read off the PDFs by eye (number, boundaries, Part, section, pages)."""
    p = records["2025-26"][0]
    assert p["text"].startswith("This Budget continues our Government’s efforts to: a) accelerate")
    assert p["section"] is None or p["section"] == "Introduction"
    last = records["2025-26"][-1]
    assert last["text"].endswith("I commend the budget to this august House. Jai Hind.")
    assert records["2024-25"][-1]["text"].endswith("Jai Hind.")
    b = next(r for r in records["2026-27"] if r["para_no"] == 98)
    assert b["part"] == "B" and b["section"] == "Direct Taxes"
    assert b["text"] == "Now I present my proposals on Direct Taxes."
    assert next(r for r in records["2024-25-interim"] if r["para_no"] == 87)["section"] == "Direct taxes"
    pulses = next(r for r in records["2025-26"] if r["para_no"] == 15)
    assert pulses["section"] == "Aatmanirbharta in Pulses"
    assert pulses["text"].startswith("Ten years ago, we made concerted efforts")


def test_amounts_are_verbatim_substrings(records):
    total = 0
    for rows in records.values():
        for r in rows:
            for a in r["amounts"]:
                assert r["text"][a["start"]:a["end"]] == a["text"]
                total += 1
    assert total > 300
    assert any(a["text"] == "₹ 1,000 crore" for r in records["2024-25"] for a in r["amounts"])


def test_thirty_random_but_reproducible_samples_exist_with_text(records):
    import random

    rng = random.Random(2026)
    sample = [r for rows in records.values() for r in rng.sample(rows, 5)]
    assert len(sample) == 30
    for r in sample:
        assert len(r["text"]) >= 30 and r["text"][0].isupper() or r["text"][0] in "‘“("
        assert isinstance(r["page_start"], int) and r["part"] in ("A", "B")


def test_segmentation_is_deterministic(records):
    again = segment(read_lines(PROCESSED / "2024-25.lines.jsonl"))
    assert [p.text for p in again.paragraphs] == [r["text"] for r in records["2024-25"]]


def test_only_in_window_speeches_are_published(records):
    window = {s.speech_id for s in load_manifest(DATA_DIR).speeches if s.in_window}
    assert set(records) <= window


def test_ingest_report_lists_all_six_speeches():
    text = Path(PROCESSED / "ingest_report.md").read_text(encoding="utf-8")
    for label in ("2022-23", "2023-24", "Interim Budget 2024-25", "Budget 2024-25",
                  "2025-26", "2026-27"):
        assert label in text
    assert "failed" not in text.split("\n\n")[1]  # the table
