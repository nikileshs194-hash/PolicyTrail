"""Phase 1: acquisition with fake HTTP. One test per exit-criterion scenario."""

from __future__ import annotations

import json

import pytest

from policytrail.sync.detect import head_vs_file
from policytrail.sync.discover import (
    Link,
    extract_links,
    extract_year_start,
    next_fiscal_year,
    speech_pdf_links,
)
from policytrail.sync.engine import RunLocked, run_lock
from policytrail.sync.http import Forbidden, HeadInfo, HttpFailure, PoliteClient
from policytrail.sync.manifest import (
    BASE,
    FileRec,
    Manifest,
    active_file,
    compute_window,
    load_manifest,
    manifest_path,
    save_manifest,
    seed_manifest,
)

from .conftest import FOLDER_URL, SPEECH_URL, make_pdf


@pytest.fixture
def pdf_a(tmp_path):
    return make_pdf(tmp_path / "a.pdf", salt="a")


@pytest.fixture
def pdf_b(tmp_path):
    return make_pdf(tmp_path / "b.pdf", salt="b")


# ----------------------------------------------------------------------- new / unchanged


def test_new_speech_is_downloaded_and_stored_by_hash(make_engine, site, pdf_a):
    engine, data = make_engine()
    site.set(SPEECH_URL, pdf_a, **{"Last-Modified": "Mon, 01 Dec 2025 10:00:00 GMT"})
    s = engine.run()
    assert (s.new, s.updated, s.unchanged) == (1, 0, 0)
    assert s.status == "changes" and s.marked_for_ingestion == ["2025-26"]
    m = load_manifest(data)
    rec = active_file(m, "2025-26")
    assert (data / rec.path).read_bytes() == pdf_a
    assert rec.path == f"raw/2025-26/{rec.sha256}.pdf"
    assert m.speeches[0].active_sha256 == rec.sha256
    assert (data / "sync_runs.jsonl").read_text().count("\n") == 1


def test_second_run_makes_zero_downloads(make_engine, site, pdf_a):
    engine, _ = make_engine()
    site.set(SPEECH_URL, pdf_a, **{"Last-Modified": "Mon, 01 Dec 2025 10:00:00 GMT"})
    engine.run()
    s = engine.run()
    assert (s.new, s.updated, s.unchanged, s.status) == (0, 0, 1, "no-change")
    assert site.gets(SPEECH_URL) == 1  # only the very first run downloaded


# ------------------------------------------------------------------- updated / re-upload


def test_updated_speech_supersedes_old_version(make_engine, site, pdf_a, pdf_b):
    engine, data = make_engine()
    site.set(SPEECH_URL, pdf_a)
    engine.run()
    site.set(SPEECH_URL, pdf_b)  # same title page, different bytes
    s = engine.run()
    assert (s.updated, s.new) == (1, 0)
    m = load_manifest(data)
    statuses = sorted(f.status for f in m.files)
    assert statuses == ["active", "superseded"]
    assert (data / active_file(m, "2025-26").path).read_bytes() == pdf_b


def test_reupload_same_bytes_new_date_is_not_an_update(make_engine, site, pdf_a):
    engine, data = make_engine()
    site.set(SPEECH_URL, pdf_a, **{"Last-Modified": "Mon, 03 Feb 2025 10:00:00 GMT"})
    engine.run()
    site.set(SPEECH_URL, pdf_a, **{"Last-Modified": "Mon, 24 Nov 2025 10:00:00 GMT"})
    s = engine.run()
    assert (s.updated, s.new, s.same_hash) == (0, 0, 1)
    assert s.marked_for_ingestion == []
    rec = active_file(load_manifest(data), "2025-26")
    assert rec.http_last_modified == "Mon, 24 Nov 2025 10:00:00 GMT"  # metadata refreshed


def test_hash_decides_even_when_size_differs_not_dates(make_engine, site, pdf_a, pdf_b):
    engine, _ = make_engine()
    site.set(SPEECH_URL, pdf_a, **{"Last-Modified": "Mon, 01 Dec 2025 10:00:00 GMT"})
    engine.run()
    # same Last-Modified but different size: still detected
    site.set(SPEECH_URL, pdf_b + b"\n", **{"Last-Modified": "Mon, 01 Dec 2025 10:00:00 GMT"})
    assert engine.run().updated == 1


# ------------------------------------------------------------------------ 404 / 403 / bad


def test_broken_link_falls_back_to_year_folder(make_engine, site, pdf_a):
    engine, data = make_engine()
    site.set(FOLDER_URL, pdf_a)  # SPEECH_URL is 404
    s = engine.run()
    assert s.new == 1 and not s.errors
    m = load_manifest(data)
    assert m.speeches[0].known_urls[0] == FOLDER_URL  # remembered for next month


def test_http_403_is_recorded_not_bypassed(make_engine, site, pdf_a):
    engine, data = make_engine()
    site.set(SPEECH_URL, pdf_a)
    engine.run()
    good = active_file(load_manifest(data), "2025-26").sha256
    for url in (f"{BASE}/index.php", f"{BASE}/bspeech.php", SPEECH_URL):
        site.set(url, status=403, ctype="text/html")
    s = engine.run()
    assert s.status == "failed"
    assert any("403" in e for e in s.errors)
    assert any("data/inbox" in w for w in s.warnings)
    assert active_file(load_manifest(data), "2025-26").sha256 == good  # last good copy kept


def test_403_is_never_retried(cfg):
    import re

    import responses

    with responses.RequestsMock() as rsps:
        rsps.add(responses.HEAD, re.compile(r".*"), status=403)
        client = PoliteClient("t", 0, 3, sleep=lambda s: None)
        with pytest.raises(Forbidden):
            client.head("https://x.example/a.pdf")
        assert len(rsps.calls) == 1


def test_5xx_is_retried_with_backoff_then_succeeds():
    import re

    import responses

    sleeps: list[float] = []
    with responses.RequestsMock() as rsps:
        rsps.add(responses.HEAD, re.compile(r".*"), status=503)
        rsps.add(responses.HEAD, re.compile(r".*"), status=503)
        rsps.add(responses.HEAD, re.compile(r".*"), status=200, headers={"Content-Length": "5"})
        client = PoliteClient("t", 0, 3, sleep=sleeps.append)
        info = client.head("https://x.example/a.pdf")
    assert info.status == 200 and info.content_length == 5
    assert sleeps == [1, 2]  # exponential back-off


def test_5xx_gives_up_after_retries():
    import re

    import responses

    with responses.RequestsMock() as rsps:
        rsps.add(responses.HEAD, re.compile(r".*"), status=500)
        client = PoliteClient("t", 0, 2, sleep=lambda s: None)
        with pytest.raises(HttpFailure):
            client.head("https://x.example/a.pdf")
        assert len(rsps.calls) == 3


def test_request_delay_is_enforced():
    import re

    import responses

    now = [0.0]
    slept: list[float] = []
    with responses.RequestsMock() as rsps:
        rsps.add(responses.HEAD, re.compile(r".*"), status=200)
        rsps.add(responses.HEAD, re.compile(r".*"), status=200)
        client = PoliteClient("t", 2.0, 0, sleep=slept.append, clock=lambda: now[0])
        client.head("https://x.example/1")
        now[0] = 0.5
        client.head("https://x.example/2")
    assert slept == [pytest.approx(1.5)]


def test_user_agent_is_honest():
    c = PoliteClient("PolicyTrail/1.0 (academic mini project)", 0)
    assert c.session.headers["User-Agent"].startswith("PolicyTrail/")


def test_html_error_page_served_as_pdf_is_rejected(make_engine, site):
    engine, data = make_engine()
    site.set(SPEECH_URL, b"<html>" + b"x" * 600 + b"</html>", ctype="application/pdf")
    s = engine.run()
    assert s.new == 0 and len(s.rejected) == 1
    assert "%PDF" in s.rejected[0]["reason"]
    assert not list((data / "staging").iterdir())  # staging cleaned up


def test_wrong_content_type_is_rejected_before_download(make_engine, site, pdf_a):
    engine, _ = make_engine()
    site.set(SPEECH_URL, pdf_a, ctype="text/html")
    s = engine.run()
    assert s.new == 0 and "content type" in s.rejected[0]["reason"]
    assert site.gets(SPEECH_URL) == 0


def test_twenty_byte_file_is_rejected(make_engine, site, cfg):
    cfg.ingestion.min_bytes = 100_000  # the real threshold
    engine, _ = make_engine()
    site.set(SPEECH_URL, b"x" * 20)
    s = engine.run()
    assert s.new == 0 and "too small" in s.rejected[0]["reason"]


def test_pdf_without_recognised_title_is_rejected(make_engine, site, tmp_path):
    engine, _ = make_engine()
    site.set(SPEECH_URL, make_pdf(tmp_path / "x.pdf", title="ANNUAL REPORT"))
    s = engine.run()
    assert s.new == 0 and "title page" in s.rejected[0]["reason"]


def test_scanned_pdf_without_text_is_rejected(make_engine, site, cfg, tmp_path):
    import pymupdf

    cfg.ingestion.min_text_chars = 50_000
    engine, _ = make_engine()
    doc = pymupdf.open()
    for _ in range(4):
        doc.new_page()
    p = tmp_path / "scan.pdf"
    doc.save(p)
    site.set(SPEECH_URL, p.read_bytes() + b"\n%" + b"0" * 400)
    s = engine.run()
    assert s.new == 0 and s.rejected


# -------------------------------------------------------------- new speech / interim / window


def test_new_budget_joins_window_and_oldest_leaves(make_engine, site, tmp_path):
    engine, data = make_engine(seed_manifest())
    new_url = f"{BASE}/budget2027-28/doc/budget_speech.pdf"  # next-year folder is probed
    site.set(new_url, make_pdf(tmp_path / "n.pdf", "BUDGET 2027-2028", "February 1, 2027"))
    s = engine.run()
    assert s.new == 1 and "2027-28" in s.marked_for_ingestion
    m = load_manifest(data)
    by = {sp.speech_id: sp for sp in m.speeches}
    assert by["2027-28"].in_window and not by["2022-23"].in_window
    assert by["2023-24"].in_window


def test_interim_and_full_2024_are_separate(make_engine, site, tmp_path):
    engine, data = make_engine(Manifest(speeches=[]))
    # the inbox identifies speeches by title page only, never by file name
    inbox = data / "inbox"
    inbox.mkdir(exist_ok=True)
    make_pdf(inbox / "one.pdf", "INTERIM BUDGET 2024-2025", "February 1, 2024", salt="i")
    make_pdf(inbox / "two.pdf", "BUDGET 2024-2025", "July 23, 2024", salt="f")
    s = engine.run()
    m = load_manifest(data)
    assert sorted(sp.speech_id for sp in m.speeches) == ["2024-25", "2024-25-interim"]
    assert [sp.speech_id for sp in m.speeches] == ["2024-25-interim", "2024-25"]  # date order
    assert s.new == 2


def test_window_and_fiscal_year_helpers():
    m = seed_manifest()
    assert all(sp.in_window for sp in m.speeches)
    assert [sp.speech_id for sp in m.speeches] == [
        "2022-23", "2023-24", "2024-25-interim", "2024-25", "2025-26", "2026-27"]
    assert [sp.order for sp in m.speeches] == [1, 2, 3, 4, 5, 6]
    assert next_fiscal_year("2026-27") == "2027-28"
    assert next_fiscal_year("2099-00") == "2100-01"
    compute_window(m, 3)
    assert [sp.in_window for sp in m.speeches] == [False, False, True, True, True, True]


# ----------------------------------------------------------------------------- dry run


def test_dry_run_downloads_and_writes_nothing(make_engine, site, pdf_a):
    engine, data = make_engine()
    site.set(SPEECH_URL, pdf_a)
    before = manifest_path(data).read_text()
    s = engine.run(dry_run=True)
    assert s.status == "dry-run" and s.would_download == [SPEECH_URL]
    assert site.gets(SPEECH_URL) == 0
    assert manifest_path(data).read_text() == before
    assert not (data / "sync_runs.jsonl").exists()
    assert not (data / "raw").exists()


def test_dry_run_on_known_unchanged_reports_zero_new_zero_updated(make_engine, site, pdf_a):
    engine, _ = make_engine()
    site.set(SPEECH_URL, pdf_a)
    engine.run()
    s = engine.run(dry_run=True)
    assert (s.new, s.updated, s.unchanged, s.would_download) == (0, 0, 1, [])


# ---------------------------------------------------------------- discovery + filtering


def test_discovery_keeps_speech_pdfs_only(site):
    html = """
    <a href="doc/bspeech/bs2025_26.pdf">Budget Speech</a>
    <a href="/doc/Budget_Speech.docx">Word</a>
    <a href="doc/impbud2025-26.pdf">Implementation of Budget Announcements</a>
    <a href="doc/Budget_Highlights.pdf">Highlights</a>
    <a href="javascript:void(0)">x</a><a href="#top">top</a>
    <a href="budget2023-24/doc/budget_speech.pdf">Speech 2023-24</a>"""
    links = speech_pdf_links(extract_links(html, f"{BASE}/bspeech.php"))
    assert [link.url for link in links] == [
        f"{BASE}/doc/bspeech/bs2025_26.pdf", f"{BASE}/budget2023-24/doc/budget_speech.pdf"]


@pytest.mark.parametrize("url,expected", [
    ("https://x/doc/bspeech/bs202223.pdf", 2022),
    ("https://x/doc/bspeech/bs2024_25(I).pdf", 2024),
    ("https://x/budget2023-24/doc/budget_speech.pdf", 2023),
    ("https://x/doc/bspeech/bs199899.pdf", None),
    ("https://x/doc/bspeech/bs1947_48.pdf", None),
    ("https://x/doc/Budget_Speech.pdf", None),
])
def test_year_extraction(url, expected):
    assert extract_year_start(url) == expected


def test_old_archive_links_are_skipped_not_downloaded(make_engine, site, pdf_a):
    engine, _ = make_engine()
    site.set(SPEECH_URL, pdf_a)
    site.set_pages(
        '<a href="doc/bspeech/bs202021.pdf">2020-21</a><a href="doc/bspeech/bs2019_20.pdf">x</a>'
        '<a href="doc/bspeech/bs2026_27.pdf">2026-27</a>')
    s = engine.run(dry_run=True)
    assert s.skipped_outside_window == 2
    # the in-window archive link is a candidate (404 here -> a broken-link warning, not an error)
    assert any("broken link" in w and "bs2026_27" in w for w in s.warnings)
    assert not s.errors


def test_imported_file_without_source_url_is_unchanged_when_size_matches(make_engine, site):
    """Real case: files were imported from disk, so no URL or server metadata was recorded."""
    from .conftest import make_pdf as mk

    engine, data = make_engine()
    raw = data / "raw"
    raw.mkdir(exist_ok=True)
    body = mk(raw / "local.pdf", salt="imp")
    engine.import_local()
    site.set(SPEECH_URL, body, **{"Last-Modified": "Mon, 22 Jul 2024 19:00:42 GMT"})
    s = engine.run()
    assert (s.unchanged, s.new, s.updated) == (1, 0, 0) and site.gets(SPEECH_URL) == 0
    # the first match taught the record the server's Last-Modified
    assert load_manifest(data).files[0].http_last_modified == "Mon, 22 Jul 2024 19:00:42 GMT"


def test_second_url_for_same_file_is_recognised_by_hash(make_engine, site, pdf_a):
    engine, data = make_engine()
    site.set(SPEECH_URL, pdf_a)
    engine.run()
    other = f"{BASE}/doc/bspeech/bs2025_26_copy.pdf"
    site.set(other, pdf_a)
    site.set_pages('<a href="doc/bspeech/bs2025_26_copy.pdf">copy</a>')
    s = engine.run()
    assert (s.same_hash, s.new, s.updated) == (1, 0, 0)
    assert other in load_manifest(data).speeches[0].known_urls


# ---------------------------------------------------------------------- inbox / import


def test_inbox_file_is_picked_up_and_bad_ones_quarantined(make_engine, site, tmp_path):
    engine, data = make_engine()
    inbox = data / "inbox"
    inbox.mkdir(exist_ok=True)
    make_pdf(inbox / "manual.pdf", salt="m")
    (inbox / "junk.pdf").write_bytes(b"not a pdf" * 100)
    s = engine.run()
    assert s.new == 1
    assert (inbox / "_rejected" / "junk.pdf").exists() and not (inbox / "manual.pdf").exists()
    assert any("junk.pdf" in r["file"] for r in s.rejected)


def test_import_local_is_idempotent_and_checks_inventory(make_engine, tmp_path):
    engine, data = make_engine(seed_manifest())
    raw = data / "raw"
    raw.mkdir(exist_ok=True)
    make_pdf(raw / "x.pdf", "BUDGET 2025-2026", "February 1, 2025", salt="zzz")
    s = engine.import_local()
    # the seeded speech has an inventory hash and this synthetic file does not match it
    assert s.new == 0 and "differs from the recorded inventory" in s.rejected[0]["reason"]
    assert (raw / "x.pdf").exists()  # left in place for a human to look at


def test_import_local_moves_matching_file(make_engine):
    engine, data = make_engine()
    raw = data / "raw"
    raw.mkdir(exist_ok=True)
    make_pdf(raw / "any_name.pdf", salt="q")
    assert engine.import_local().new == 1
    assert not list(raw.glob("*.pdf"))
    assert engine.import_local().new == 0  # second run: nothing to do


# ------------------------------------------------------------------ manifest + lock


def test_manifest_roundtrip_and_atomic_write(tmp_path):
    m = seed_manifest()
    save_manifest(m, tmp_path)
    assert load_manifest(tmp_path) == m
    assert not list(tmp_path.glob(".manifest-*"))  # no temp files left behind


def test_corrupt_manifest_is_a_clear_error(tmp_path):
    (tmp_path / "manifest.json").write_text("<<<<<<< HEAD\n{ not json", encoding="utf-8")
    with pytest.raises(ValueError, match="unreadable"):
        load_manifest(tmp_path)


def test_run_lock_refuses_overlap(tmp_path):
    with run_lock(tmp_path), pytest.raises(RunLocked), run_lock(tmp_path):
        pass
    with run_lock(tmp_path):  # released afterwards
        pass


def test_sync_run_log_is_valid_jsonl(make_engine, site, pdf_a):
    engine, data = make_engine()
    site.set(SPEECH_URL, pdf_a)
    engine.run()
    engine.run()
    rows = [json.loads(line) for line in (data / "sync_runs.jsonl").read_text().splitlines()]
    assert [r["status"] for r in rows] == ["changes", "no-change"]
    assert rows[1]["unchanged"] == 1 and rows[0]["trigger"] == "manual"


# ----------------------------------------------------------------------- detect.py


def _rec(**kw):
    base = {"sha256": "a" * 64, "speech_id": "2025-26", "bytes": 1000, "downloaded_at": "x", "pages": 3,
                "text_chars": 100, "path": "raw/x"}
    return FileRec(**{**base, **kw})


def _head(**kw):
    base = {"url": "u", "status": 200, "content_type": "application/pdf", "content_length": 1000,
                "last_modified": None, "etag": None}
    return HeadInfo(**{**base, **kw})


def test_head_comparison_rules():
    assert head_vs_file(_head(etag='"a"'), _rec(http_etag='"a"')).unchanged
    assert not head_vs_file(_head(etag='"b"'), _rec(http_etag='"a"')).unchanged
    assert head_vs_file(_head(last_modified="L1"), _rec(http_last_modified="L1")).unchanged
    assert not head_vs_file(_head(last_modified="L2"), _rec(http_last_modified="L1")).unchanged
    v = head_vs_file(_head(last_modified="L1"), _rec())  # never recorded: size decides, learn
    assert v.unchanged and v.learn_metadata
    assert not head_vs_file(_head(content_length=999), _rec()).unchanged
    assert not head_vs_file(_head(content_length=None), _rec()).unchanged  # nothing to compare


def test_link_dataclass_is_hashable():
    assert len({Link("a", "x"), Link("a", "x")}) == 1
