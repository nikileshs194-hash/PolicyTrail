"""Phase 1: cleaning rules on synthetic lines, plus the pipeline's incremental behaviour."""

from __future__ import annotations

import json

from policytrail.ingest.clean import (
    CleanStats,
    clean_lines,
    normalise_currency,
    normalise_text,
)
from policytrail.ingest.parse import RawLine, parse_pdf
from policytrail.ingest.pipeline import run_clean, write_lines
from policytrail.sync.manifest import active_file, load_manifest

from .conftest import SPEECH_URL, make_pdf

H = 842.0


def rl(page, y, text, bold=False, size=12.0, x0=72.0):
    return RawLine(page=page, page_height=H, y=y, x0=x0, size=size, bold=bold, lead_bold=bold,
                   text=text)


def texts(lines):
    return [c.text for c in lines]


# --------------------------------------------------------------------- page numbers


def test_page_number_in_margin_is_removed_but_paragraph_number_kept():
    raw = [rl(6, 90, "2"), rl(6, 130, "4. As mentioned in the interim budget"),
           rl(6, 160, "10"), rl(6, 800, "7")]
    out, st = clean_lines(raw, 10)
    assert texts(out) == ["4. As mentioned in the interim budget", "10"]  # mid-page '10' stays
    assert st.page_numbers_removed == 2


def test_page_number_variants():
    raw = [rl(1, 30, "- 12 -"), rl(2, 30, "Page 3"), rl(3, 810, "– 4 –"),
           rl(3, 300, "text")]
    out, st = clean_lines(raw, 3)
    assert texts(out) == ["text"] and st.page_numbers_removed == 3


# ------------------------------------------------------------------ running headers


def test_repeated_header_is_removed_when_on_half_the_pages():
    raw = []
    for p in range(1, 9):
        raw += [rl(p, 30, f"Union Budget 2025-26 | {p}"), rl(p, 300, f"body of page {p} here")]
    out, st = clean_lines(raw, 8)
    assert all("Union Budget" not in t for t in texts(out))
    assert st.header_footer_removed == 8 and len(out) == 8


def test_text_repeated_in_body_is_not_a_header():
    raw = [rl(p, 300, "Rs") for p in range(1, 9)]  # same text, but mid-page
    out, _ = clean_lines(raw, 8)
    assert len(out) == 8


def test_two_pages_of_repetition_is_not_enough_to_call_it_a_header():
    raw = [rl(1, 30, "Confidential"), rl(2, 30, "Confidential"), rl(3, 300, "x"), rl(4, 300, "y")]
    out, _ = clean_lines(raw, 4)
    assert "Confidential" in texts(out)


# ---------------------------------------------------------------------- hyphenation


def test_compound_hyphen_is_kept():
    out, st = clean_lines([rl(1, 100, "for large-"), rl(1, 118, "scale projects")], 1)
    assert texts(out) == ["for large-scale", "projects"] and st.hyphen_kept == 1


def test_typesetter_hyphen_dropped_only_with_evidence_in_the_document():
    raw = [rl(1, 100, "support agri-"), rl(1, 118, "culture and more"),
           rl(1, 136, "agriculture is mentioned again")]
    out, st = clean_lines(raw, 1)
    assert texts(out)[0] == "support agriculture" and st.hyphen_joined == 1


def test_year_range_and_capitalised_compound_are_joined_with_hyphen():
    raw = [rl(1, 100, "in the Budget of 2021-"), rl(1, 118, "22. We also"),
           rl(1, 136, "for North-"), rl(1, 154, "East region")]
    out, _ = clean_lines(raw, 1)
    assert texts(out) == ["in the Budget of 2021-22.", "We also", "for North-East", "region"]


def test_trailing_hyphen_idioms_are_left_alone():
    raw = [rl(1, 100, "not exceeding Rs. 1000/-"), rl(1, 118, "namely: -"), rl(1, 136, "next")]
    out, st = clean_lines(raw, 1)
    assert texts(out)[0].endswith("1000/-") and texts(out)[1] == "namely: -"
    assert st.hyphen_joined == st.hyphen_kept == 0


def test_hyphen_across_page_break_records_both_pages():
    out, _ = clean_lines([rl(3, 700, "enabling inter-"), rl(4, 110, "operability of data")], 4)
    assert out[0].text == "enabling inter-operability" and (out[0].page, out[0].page_end) == (3, 4)


def test_line_emptied_by_a_join_is_removed():
    out, _ = clean_lines([rl(1, 100, "set-up for agri-"), rl(1, 118, "startups")], 1)
    assert texts(out) == ["set-up for agri-startups"]


# ----------------------------------------------------------------- text normalisation


def test_backtick_rupee_is_repaired_only_when_not_glued_to_letters():
    st = CleanStats()
    assert normalise_text("was ` 30,000/-", st) == "was ₹ 30,000/-"
    assert normalise_text("( ` in crore)", st) == "( ₹ in crore)"
    assert normalise_text("it`s", st) == "it`s"
    assert st.rupee_glyphs_repaired == 2


def test_bullets_ligatures_nbsp_soft_hyphen_and_spacing():
    st = CleanStats()
    out = normalise_text("  of ﬁnancial­sector   plans", st)
    assert out == "• of financialsector plans"
    assert st.private_use_mapped == 1
    assert normalise_text("ab", st) == "ab" and st.private_use_dropped == 1


def test_rupee_text_is_preserved_in_storage_and_normalised_for_search():
    stored = normalise_text("Rs. 500 crore and ₹ 1.5 lakh crore")
    assert stored == "Rs. 500 crore and ₹ 1.5 lakh crore"  # exactly as written
    assert normalise_currency(stored) == "Rs 500 crore and Rs 1.5 lakh crore"


def test_devanagari_is_preserved():
    assert normalise_text("सबका साथ") == "सबका साथ"


# ------------------------------------------------------------------- parse + pipeline


def test_parse_joins_number_and_text_on_one_visual_line(tmp_path):
    import pymupdf

    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 100), "4.", fontsize=12, fontname="hebo")
    page.insert_text((100, 100), "As mentioned in the interim budget", fontsize=12)
    p = tmp_path / "t.pdf"
    doc.save(p)
    lines, pages = parse_pdf(p)
    assert pages == 1 and lines[0].text == "4. As mentioned in the interim budget"
    assert lines[0].lead_bold is True and lines[0].bold is False


def test_pipeline_is_incremental_and_deterministic(make_engine, site, tmp_path):
    engine, data = make_engine()
    site.set(SPEECH_URL, make_pdf(tmp_path / "p.pdf"))
    engine.run()
    first = run_clean(data)
    assert isinstance(first["2025-26"], CleanStats)
    lines_file = data / "processed" / "2025-26.lines.jsonl"
    body = lines_file.read_bytes()
    assert run_clean(data)["2025-26"] == "unchanged (already cleaned)"
    forced = run_clean(data, force=True)
    assert isinstance(forced["2025-26"], CleanStats)
    assert lines_file.read_bytes() == body  # byte-identical on re-run
    assert "Budget 2025-26" in (data / "processed" / "clean_report.md").read_text()
    # page numbers in the synthetic PDF (top of pages 2-4) are gone
    first_page_lines = [json.loads(x) for x in body.decode().splitlines()]
    assert not [x for x in first_page_lines if x["text"].isdigit() and x["page"] > 1]


def test_pipeline_skips_speeches_outside_window_and_without_pdf(make_engine, tmp_path):
    from policytrail.sync.manifest import seed_manifest

    _engine, data = make_engine(seed_manifest())
    res = run_clean(data, window_years=2)
    assert res["2022-23"].startswith("skipped (outside")
    assert res["2026-27"].startswith("skipped (no PDF")


def test_write_lines_format(tmp_path):
    from policytrail.ingest.clean import CleanLine

    p = tmp_path / "x.jsonl"
    write_lines(p, [CleanLine(1, 1, 10.0, 72.0, 12.0, False, True, "café")])
    row = json.loads(p.read_text(encoding="utf-8"))
    assert row == {"page": 1, "page_end": 1, "y": 10.0, "x0": 72.0, "size": 12.0, "bold": False,
                   "lead_bold": True, "text": "café"}


def test_active_file_helper_after_sync(make_engine, site, tmp_path):
    engine, data = make_engine()
    site.set(SPEECH_URL, make_pdf(tmp_path / "p.pdf"))
    engine.run()
    assert active_file(load_manifest(data), "2025-26") is not None
