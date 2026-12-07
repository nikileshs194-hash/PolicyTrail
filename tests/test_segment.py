"""Phase 2: segmentation, structural checks, amounts and the paragraph pipeline (synthetic data)."""

from __future__ import annotations

import json

import pymupdf

from policytrail.ingest.amounts import extract_amounts
from policytrail.ingest.checks import check_speech
from policytrail.ingest.clean import CleanLine, clean_lines, normalise_text
from policytrail.ingest.paragraphs import (
    build_records,
    context_text,
    paragraph_id,
    run_segment,
)
from policytrail.ingest.parse import parse_pdf
from policytrail.ingest.pipeline import write_lines
from policytrail.ingest.segment import find_body_start, join_heading_lines, segment

from .conftest import SPEECH_URL, make_pdf


class B:
    """Tiny builder of CleanLine lists: one visual line per call, y grows down the page."""

    def __init__(self):
        self.lines: list[CleanLine] = []
        self.page = 5
        self.y = 100.0

    def _add(self, text, bold=False, lead=False, size=12.0, gap=14.6, page=None):
        if page is not None and page != self.page:
            self.page, self.y = page, 100.0
        self.y += gap
        self.lines.append(CleanLine(self.page, self.page, self.y, 115.2, size, bold, lead, text))
        return self

    def para(self, no, text, **kw):
        return self._add(f"{no}. {text}", lead=True, gap=kw.pop("gap", 26.0), **kw)

    def text(self, text, **kw):
        return self._add(text, **kw)

    def heading(self, text, **kw):
        return self._add(text, bold=True, gap=kw.pop("gap", 26.0), **kw)

    def marker(self, text):
        return self._add(text, bold=True, gap=30.0, size=14.0)


def nos(res):
    return [p.para_no for p in res.paragraphs]


# ----------------------------------------------------------------------- numbering


def test_simple_numbering_and_text_without_the_number():
    b = B().para(1, "First paragraph starts here").text("and carries on.").para(
        2, "Second paragraph.").para(3, "Third.")
    res = segment(b.lines)
    assert nos(res) == [1, 2, 3]
    assert res.paragraphs[0].text == "First paragraph starts here and carries on."
    assert res.paragraphs[1].text == "Second paragraph."


def test_cover_and_contents_before_paragraph_one_are_skipped():
    b = B()
    b.text("CONTENTS", bold=True).text("1. Establishment of services 129").text("2. Something 67")
    b.text("Hon’ble Speaker,").para(1, "Real start of the speech.").para(2, "Next one.")
    res = segment(b.lines)
    assert nos(res) == [1, 2] and res.skipped_before_body == 4
    assert find_body_start(b.lines) == 4


def test_list_items_stay_inside_their_paragraph():
    b = B().para(1, "The Budget will:").text("1) accelerate growth;").text("2) secure inclusive").text(
        "development;").text("a) deliver reforms.").text("3. build the economy.").para(2, "Next.")
    res = segment(b.lines)
    assert nos(res) == [1, 2]
    assert "1) accelerate growth; 2) secure inclusive development; a) deliver reforms." in (
        res.paragraphs[0].text)
    assert "3. build the economy." in res.paragraphs[0].text  # a plain "3." is not a paragraph start


def test_a_bold_looking_number_that_is_not_the_next_number_is_not_a_paragraph():
    b = B().para(1, "Intro.").para(7, "this is a list item numbered seven").para(2, "Second.")
    res = segment(b.lines)
    assert nos(res) == [1, 2]
    assert "7. this is a list item numbered seven" in res.paragraphs[0].text


def test_small_jump_is_accepted_with_a_warning_big_jump_is_not():
    b = B().para(1, "One.").para(3, "Three (two is missing).").para(4, "Four.")
    res = segment(b.lines, max_gap=3)
    assert nos(res) == [1, 3, 4]
    assert any("jumps 2 -> 3" in w for w in res.warnings)
    b = B().para(1, "One.").para(9, "Nine.").para(2, "Two.")
    assert nos(segment(b.lines)) == [1, 2]


def test_number_printed_with_a_space_before_the_full_stop():
    b = B().para(1, "One.")
    b._add("2 . Hon’ble Speaker, Sir, I thank all taxpayers.", lead=True)
    assert nos(segment(b.lines)) == [1, 2]


def test_no_paragraph_one_gives_a_warning_and_no_paragraphs():
    res = segment(B().text("just some text").lines)
    assert res.paragraphs == [] and "no paragraph 1" in res.warnings[0]


def test_paragraph_across_a_page_break_is_one_record_with_two_pages():
    b = B().para(1, "Starts at the bottom of a page", page=5)
    b.text("and ends at the top of the next.", page=6).para(2, "Next.")
    res = segment(b.lines)
    p = res.paragraphs[0]
    assert (p.page_start, p.page_end) == (5, 6) and "bottom of a page and ends" in p.text


def test_line_already_joined_across_pages_uses_page_end():
    b = B().para(1, "A line that crosses")
    b.lines[-1].page_end = 6
    assert segment(b.lines).paragraphs[0].page_end == 6


# ---------------------------------------------------------------- parts and headings


def test_part_markers_switch_the_part_and_reset_the_section():
    b = B().heading("Agriculture").para(1, "Farm.").marker("PART - B").para(2, "Tax.")
    b.marker("Part B")  # restated marker in the same part keeps the part
    res = segment(b.lines)
    # heading before paragraph 1 comes from lines before the body, so it is not used
    assert [(p.para_no, p.part) for p in res.paragraphs] == [(1, "A"), (2, "B")]
    assert res.paragraphs[1].section is None


def test_part_marker_forms():
    for form in ("PART B", "PART-B", "PART – B", "PART–B", "Part B", "part b"):
        b = B().para(1, "A.").marker(form).para(2, "B.")
        assert segment(b.lines).paragraphs[1].part == "B", form


def test_restating_part_a_inside_part_a_keeps_the_section():
    b = B().para(1, "A.").heading("Reform Express").para(2, "B.").marker("Part A").para(3, "C.")
    res = segment(b.lines)
    assert res.paragraphs[2].section == "Reform Express" and res.paragraphs[2].part == "A"


def test_section_heading_applies_until_the_next_heading():
    b = B().para(1, "Intro.").heading("Agriculture").para(2, "Farm one.").para(3, "Farm two.")
    b.heading("Education").para(4, "School.")
    res = segment(b.lines)
    assert [p.section for p in res.paragraphs] == [None, "Agriculture", "Agriculture", "Education"]
    assert res.headings == ["Agriculture", "Education"]


def test_wrapped_heading_is_joined_and_stacked_headings_use_a_separator():
    b = B().para(1, "Intro.")
    b.heading("Mission Shakti, Mission Vatsalya,")
    b.heading("Saksham Anganwadi & Poshan 2.0", gap=14.6)
    b.para(2, "Text.")
    b.heading("Priority 1: Agriculture").heading("Transforming research").para(3, "More.")
    res = segment(b.lines)
    assert res.paragraphs[1].section == "Mission Shakti, Mission Vatsalya, Saksham Anganwadi & Poshan 2.0"
    assert res.paragraphs[2].section == "Priority 1: Agriculture > Transforming research"


def test_lowercase_continuation_joins_even_when_the_line_gap_is_large():
    g = [CleanLine(5, 5, 100.0, 115.2, 14.0, True, False, "Research and Innovation, growth,"),
         CleanLine(5, 5, 140.0, 115.2, 14.0, True, False, "and development")]
    assert join_heading_lines(g) == "Research and Innovation, growth, and development"


def test_bold_line_in_the_middle_of_a_paragraph_is_not_a_heading():
    b = B().para(1, "A scheme called").text("Pradhan Mantri Yojana", bold=True).text(
        "will be launched this year.").para(2, "Next.")
    res = segment(b.lines)
    assert nos(res) == [1, 2] and res.headings == []
    assert "Pradhan Mantri Yojana will be launched" in res.paragraphs[0].text


def test_long_bold_sentence_is_text_not_a_heading():
    sentence = "This is a long bold sentence that ends with a full stop and is clearly not a heading."
    b = B().para(1, "Intro.").text(sentence, bold=True).para(2, "Next.")
    assert segment(b.lines).headings == []


def test_salutation_between_heading_and_paragraph_is_dropped_and_heading_kept():
    b = B().para(1, "Part A text.").marker("PART B").heading("Direct Taxes")
    b.text("Hon’ble Speaker Sir,").para(2, "Now I present proposals.")
    res = segment(b.lines)
    assert res.paragraphs[1].section == "Direct Taxes"
    assert res.salutations == 1 and res.orphan_lines == []


def test_closing_asterisks_are_not_part_of_the_last_paragraph():
    b = B().para(1, "Finally, I commend this Budget.").text("*****")
    assert segment(b.lines).paragraphs[0].text == "Finally, I commend this Budget."


# ---------------------------------------------------------------------- annexures


def test_annexure_marker_ends_the_body_and_its_tables_are_excluded():
    b = B().para(1, "Last paragraph of the speech.")
    b.marker("Annexure to Part A")
    b.heading("1. Employment Linked Incentive")
    b.para(2, "table row that looks like a paragraph").text("Item 3 crore")
    res = segment(b.lines)
    assert nos(res) == [1] and res.annexure_lines == 4
    assert res.annexure_marker.startswith("Annexure to Part A")
    assert all("table row" not in p.text and "Item" not in p.text for p in res.paragraphs)


def test_annexure_forms_old_and_new():
    for form in ("Annexure 1", "Annexures to Part A", "Annex to Part A of Budget Speech",
                 "ANNEXURE TO PART B"):
        b = B().para(1, "Body.").marker(form).text("table")
        assert nos(segment(b.lines)) == [1] and segment(b.lines).annexure_marker, form


def test_the_word_annexure_inside_a_paragraph_does_not_stop_the_body():
    b = B().para(1, "Details are in Annexure B.").para(2, "More.")
    assert nos(segment(b.lines)) == [1, 2]


def test_speech_without_annexures_runs_to_the_end():
    res = segment(B().para(1, "One.").para(2, "Two. Jai Hind.").lines)
    assert nos(res) == [1, 2] and res.annexure_marker is None


# -------------------------------------------------------------------------- checks


def good(n=5, parts=True):
    b = B()
    for i in range(1, n + 1):
        if parts and i == n:
            b.marker("PART B")
        b.para(i, f"Paragraph number {i} has enough words to be real.")
    return segment(b.lines)


def test_checks_pass_on_a_clean_speech():
    r = check_speech(good(5), expected_last=5)
    assert r.ok and r.errors == []


def test_checks_flag_missing_expected_count_and_wrong_last_number():
    assert any("no expected" in w for w in check_speech(good(5), None).warnings)
    r = check_speech(good(5), expected_last=9)
    assert not r.ok and any("expected 9" in e for e in r.errors)
    assert check_speech(good(5), expected_last=7, tolerance=2).ok


def test_checks_flag_empty_paragraph_and_missing_part_b():
    res = good(2, parts=False)
    res.paragraphs[1].text = "  "
    r = check_speech(res, 2)
    assert any("paragraph 2 is empty" in e for e in r.errors)
    assert any("no Part B" in w for w in r.warnings)


def test_checks_flag_numbering_problems():
    res = good(4)
    res.paragraphs[2].para_no = 9  # gap and wrong order
    r = check_speech(res, 4)
    assert any("gap of" in e for e in r.errors)
    res = good(4)
    res.paragraphs[1].para_no = 1
    assert any("not increasing" in e for e in check_speech(res, 4).errors)
    res = good(4)
    res.paragraphs[0].para_no = 2
    assert any("expected 1" in e for e in check_speech(res, 4).errors)


def test_checks_flag_part_order_and_no_paragraphs():
    res = good(4)
    res.paragraphs[0].part = "B"
    assert any("Part A missing" in e for e in check_speech(res, 4).errors)
    res = good(4)
    res.paragraphs[3].part = "A"
    res.paragraphs[2].part = "B"
    assert any("after Part B" in e for e in check_speech(res, 4).errors)
    assert not check_speech(segment([]), 4).ok


def test_checks_warn_on_skipped_numbers_and_short_paragraphs():
    b = B().para(1, "Fine paragraph text goes here.").para(3, "Tiny.").marker("PART B").para(
        4, "Another fine paragraph of text.")
    r = check_speech(segment(b.lines), 4)
    assert r.ok
    assert any("skipped" in w for w in r.warnings) and any("very short" in w for w in r.warnings)


# ------------------------------------------------------------------------- amounts


def test_amounts_are_returned_exactly_as_written_with_offsets():
    t = "A fund of ₹ 1,000 crore, Rs 500 crore and Rs. 2.5 lakh crore for 1 crore farmers at 7.5 per cent."
    hits = extract_amounts(t)
    assert [(h["kind"], h["text"]) for h in hits] == [
        ("money", "₹ 1,000 crore"), ("money", "Rs 500 crore"), ("money", "Rs. 2.5 lakh crore"),
        ("count", "1 crore farmers"), ("percent", "7.5 per cent")]
    for h in hits:
        assert t[h["start"]:h["end"]] == h["text"]


def test_amounts_edge_cases():
    assert extract_amounts("no numbers here") == []
    assert extract_amounts("In 2025-26 the year is not an amount") == []
    assert [h["text"] for h in extract_amounts("₹12 lakh income")] == ["₹12 lakh"]
    assert [h["text"] for h in extract_amounts("a 10% rate")] == ["10%"]
    # a count is not double counted inside a money amount
    assert [h["kind"] for h in extract_amounts("₹ 5 lakh crore investment")] == ["money"]


# ------------------------------------------------------------- records and pipeline


def test_context_text_and_ids():
    assert paragraph_id("2025-26", 63) == "2025-26_p063"
    assert context_text("Budget 2025-26", "A", "Agriculture", 63, "Text.") == (
        "Budget 2025-26 | Part A | Agriculture | Para 63 | Text.")
    assert context_text("Budget 2025-26", "B", None, 5, "T") == "Budget 2025-26 | Part B | Para 5 | T"


def test_records_have_links_hash_and_schema(make_engine, site, tmp_path):
    engine, data = make_engine()
    site.set(SPEECH_URL, make_pdf(tmp_path / "p.pdf"))
    engine.run()
    from policytrail.sync.manifest import load_manifest, speech_by_id

    speech = speech_by_id(load_manifest(data), "2025-26")
    b = B().heading("x").para(1, "Allocation of ₹ 500 crore.").heading("Education").para(2, "Schools.")
    recs = build_records(speech, segment(b.lines))
    assert [r["id"] for r in recs] == ["2025-26_p001", "2025-26_p002"]
    assert recs[0]["prev_id"] is None and recs[0]["next_id"] == "2025-26_p002"
    assert recs[1]["prev_id"] == "2025-26_p001" and recs[1]["next_id"] is None
    assert recs[1]["context_text"].startswith("Budget 2025-26 | Part A | Education | Para 2 | ")
    assert recs[0]["amounts"][0]["text"] == "₹ 500 crore"
    assert len(recs[0]["text_hash"]) == 64 and recs[0]["text_hash"] != recs[1]["text_hash"]
    assert {"id", "speech_id", "label", "date", "order", "para_no", "part", "section", "text",
            "page_start", "page_end"} <= recs[0].keys()
    assert recs[0]["date"] == "2025-02-01" and recs[0]["order"] == speech.order


def _prepare(make_engine, site, tmp_path, n=4):
    engine, data = make_engine()
    site.set(SPEECH_URL, make_pdf(tmp_path / "p.pdf"))
    engine.run()
    b = B()
    for i in range(1, n + 1):
        if i == n:
            b.marker("PART B")
        b.para(i, f"Paragraph {i} about farmers and schemes in the Budget.")
    (data / "processed").mkdir(parents=True, exist_ok=True)
    write_lines(data / "processed" / "2025-26.lines.jsonl", b.lines)
    return data


def test_run_segment_writes_paragraphs_and_report(make_engine, site, tmp_path):
    data = _prepare(make_engine, site, tmp_path)
    out = run_segment(data, expected={"2025-26": 4})
    o = out["2025-26"]
    assert o.status == "published" and o.paragraphs == 4
    rows = [json.loads(x) for x in (data / "processed" / "paragraphs.jsonl").read_text(
        encoding="utf-8").splitlines()]
    assert [r["para_no"] for r in rows] == [1, 2, 3, 4] and rows[-1]["part"] == "B"
    report = (data / "processed" / "ingest_report.md").read_text(encoding="utf-8")
    assert "Budget 2025-26" in report and "published" in report
    assert not list((data / "processed").glob("*.tmp"))
    first = (data / "processed" / "paragraphs.jsonl").read_bytes()
    run_segment(data, expected={"2025-26": 4})
    assert (data / "processed" / "paragraphs.jsonl").read_bytes() == first  # deterministic


def test_failed_speech_is_not_published_and_keeps_previous_paragraphs(make_engine, site, tmp_path):
    data = _prepare(make_engine, site, tmp_path)
    run_segment(data, expected={"2025-26": 4})
    before = (data / "processed" / "paragraphs.jsonl").read_bytes()
    out = run_segment(data, expected={"2025-26": 99})  # now the check fails
    assert out["2025-26"].status == "failed" and "previous paragraphs kept" in out["2025-26"].detail
    assert (data / "processed" / "paragraphs.jsonl").read_bytes() == before
    assert "ERROR" in (data / "processed" / "ingest_report.md").read_text(encoding="utf-8")


def test_failed_first_run_publishes_nothing(make_engine, site, tmp_path):
    data = _prepare(make_engine, site, tmp_path)
    out = run_segment(data, expected={"2025-26": 99})
    assert out["2025-26"].status == "failed"
    assert (data / "processed" / "paragraphs.jsonl").read_text(encoding="utf-8") == ""


def test_speeches_without_lines_or_outside_window_are_skipped(make_engine, site, tmp_path):
    from policytrail.sync.manifest import seed_manifest

    _engine, data = make_engine(seed_manifest())  # six speeches, no PDFs
    (data / "processed").mkdir(parents=True, exist_ok=True)
    write_lines(data / "processed" / "2022-23.lines.jsonl", B().para(1, "One.").lines)
    out = run_segment(data, window_years=2)
    assert out["2022-23"].detail == "outside the five-year window"
    assert out["2025-26"].detail.startswith("not cleaned yet")
    out = run_segment(data, window_years=2, include_out_of_window=True, expected={"2022-23": 1})
    assert out["2022-23"].status == "published"


def test_single_speech_run_keeps_the_other_speeches(make_engine, site, tmp_path):
    data = _prepare(make_engine, site, tmp_path)
    run_segment(data, expected={"2025-26": 4})
    run_segment(data, expected={"2025-26": 4}, speech_ids=["2022-23"])
    rows = (data / "processed" / "paragraphs.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(rows) == 4  # 2025-26 records survived a run for another speech


# ----------------------------------------- Phase 1 -> Phase 2 on a real (synthetic) PDF


def _speech_pdf(path):
    doc = pymupdf.open()
    doc.new_page().insert_text((72, 300), "BUDGET 2025-2026", fontsize=18)  # cover
    p = doc.new_page()
    p.insert_text((300, 40), "2", fontsize=12)  # page number
    p.insert_text((115, 100), "Hon’ble Speaker,", fontsize=12, fontname="helv")
    p.insert_text((115, 140), "1.", fontsize=12, fontname="hebo")
    p.insert_text((135, 140), "This Budget continues our efforts to:", fontsize=12, fontname="helv")
    p.insert_text((135, 156), "a) accelerate growth;", fontsize=12, fontname="helv")
    p.insert_text((135, 172), "b) secure development in the 75 th year.", fontsize=12, fontname="helv")
    p.insert_text((115, 220), "Agriculture", fontsize=12, fontname="hebo")
    p.insert_text((115, 250), "2.", fontsize=12, fontname="hebo")
    p.insert_text((135, 250), "A fund of ` 500 crore will be set up and", fontsize=12, fontname="helv")
    p.insert_text((115, 760), "continues on the next page, with a trust-", fontsize=12, fontname="helv")
    p2 = doc.new_page()
    p2.insert_text((300, 40), "3", fontsize=12)
    p2.insert_text((115, 100), "based approach for all.", fontsize=12, fontname="helv")
    p2.insert_text((115, 140), "3.", fontsize=12, fontname="hebo")
    p2.insert_text((135, 140), "Closing words. Jai Hind.", fontsize=12, fontname="helv")
    p2.insert_text((115, 200), "Annexure to Part A", fontsize=12, fontname="hebo")
    p2.insert_text((115, 230), "1.", fontsize=12, fontname="hebo")
    p2.insert_text((135, 230), "A table row", fontsize=12, fontname="helv")
    doc.save(path)
    doc.close()


def test_phase1_output_feeds_phase2_end_to_end(tmp_path):
    pdf = tmp_path / "s.pdf"
    _speech_pdf(pdf)
    raw, pages = parse_pdf(pdf)
    lines, _ = clean_lines(raw, pages)
    res = segment(lines)
    assert nos(res) == [1, 2, 3]
    p1, p2, p3 = res.paragraphs
    assert "a) accelerate growth; b) secure development in the 75th year." in p1.text
    assert p2.section == "Agriculture"
    assert "₹ 500 crore" in p2.text and "trust-based approach" in p2.text  # glyph + split word
    assert (p2.page_start, p2.page_end) == (2, 3)
    assert p3.text == "Closing words. Jai Hind." and res.annexure_marker
    assert not any("table row" in p.text for p in res.paragraphs)


def test_ordinal_repair_in_cleaning():
    assert normalise_text("on the 1 st day of April, the 75 th year, 22 nd and 3 rd") == (
        "on the 1st day of April, the 75th year, 22nd and 3rd")
    assert normalise_text("Rs 1 st") == "Rs 1st"  # still an ordinal-shaped token
    assert normalise_text("paragraph 12, the item") == "paragraph 12, the item"
