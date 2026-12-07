"""Phase 2 driver: cleaned lines -> numbered paragraph records (``paragraphs.jsonl``).

Reads ``data/processed/<speech_id>.lines.jsonl`` written by Phase 1 and the manifest (label, date,
order, window). A speech that fails the structural checks is **not published**: its previous
records, if any, are kept and the report says why (never break what works).
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from itertools import pairwise
from pathlib import Path

from ..sync.manifest import Manifest, Speech, load_manifest
from .amounts import extract_amounts
from .checks import CheckResult, check_speech
from .clean import CleanLine
from .segment import SegmentResult, segment

PARAGRAPHS_FILE = "paragraphs.jsonl"
REPORT_FILE = "ingest_report.md"


@dataclass
class SpeechOutcome:
    speech_id: str
    status: str                      # published | failed | skipped
    detail: str = ""
    paragraphs: int = 0
    last_para_no: int = 0
    multi_page: int = 0
    headings: int = 0
    amounts: int = 0
    seg: SegmentResult | None = None
    checks: CheckResult = field(default_factory=CheckResult)


def read_lines(path: Path) -> list[CleanLine]:
    return [CleanLine(**json.loads(x)) for x in path.read_text(encoding="utf-8").splitlines() if x]


def paragraph_id(speech_id: str, para_no: int) -> str:
    return f"{speech_id}_p{para_no:03d}"


def context_text(label: str, part: str, section: str | None, para_no: int, text: str) -> str:
    """Contextual chunk text (A2): what gets embedded, so a paragraph carries its own setting."""
    parts = [label, f"Part {part}"] + ([section] if section else []) + [f"Para {para_no}", text]
    return " | ".join(parts)


def build_records(speech: Speech, seg: SegmentResult) -> list[dict]:
    records = []
    for p in seg.paragraphs:
        records.append({
            "id": paragraph_id(speech.speech_id, p.para_no),
            "speech_id": speech.speech_id,
            "label": speech.label,
            "date": str(speech.date_presented) if speech.date_presented else None,
            "order": speech.order,
            "para_no": p.para_no,
            "part": p.part,
            "section": p.section,
            "text": p.text,
            "page_start": p.page_start,
            "page_end": p.page_end,
            "context_text": context_text(speech.label, p.part, p.section, p.para_no, p.text),
            "prev_id": None,
            "next_id": None,
            "text_hash": hashlib.sha256(p.text.encode("utf-8")).hexdigest(),
            "amounts": extract_amounts(p.text),
        })
    for a, b in pairwise(records):  # neighbour links stay inside one speech
        a["next_id"], b["prev_id"] = b["id"], a["id"]
    return records


def _read_existing(path: Path) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            if line:
                rec = json.loads(line)
                out.setdefault(rec["speech_id"], []).append(rec)
    return out


def run_segment(
    data_dir: Path,
    window_years: int = 5,
    expected: dict[str, int] | None = None,
    tolerance: int = 2,
    max_gap: int = 3,
    speech_ids: list[str] | None = None,
    include_out_of_window: bool = False,
) -> dict[str, SpeechOutcome]:
    """Segment every speech that has cleaned lines; rewrite ``paragraphs.jsonl`` and the report."""
    expected = expected or {}
    m = load_manifest(data_dir, window_years)
    processed = data_dir / "processed"
    out_path = processed / PARAGRAPHS_FILE
    existing = _read_existing(out_path)
    outcomes: dict[str, SpeechOutcome] = {}
    keep: dict[str, list[dict]] = {}

    for speech in sorted(m.speeches, key=lambda s: s.order):
        sid = speech.speech_id
        if speech_ids and sid not in speech_ids:
            if sid in existing:
                keep[sid] = existing[sid]
            continue
        if not include_out_of_window and not speech.in_window:
            outcomes[sid] = SpeechOutcome(sid, "skipped", "outside the five-year window")
            continue
        lines_path = processed / f"{sid}.lines.jsonl"
        if not lines_path.exists():
            outcomes[sid] = SpeechOutcome(sid, "skipped", "not cleaned yet (run ingest)")
            if sid in existing:
                keep[sid] = existing[sid]
            continue
        seg = segment(read_lines(lines_path), max_gap=max_gap)
        checks = check_speech(seg, expected.get(sid), tolerance, max_gap)
        records = build_records(speech, seg)
        outcome = SpeechOutcome(
            sid, "published" if checks.ok else "failed",
            "; ".join(checks.errors), len(records),
            records[-1]["para_no"] if records else 0,
            sum(1 for r in records if r["page_end"] > r["page_start"]),
            len(seg.headings), sum(len(r["amounts"]) for r in records), seg, checks)
        outcomes[sid] = outcome
        if checks.ok:
            keep[sid] = records
        elif sid in existing:
            keep[sid] = existing[sid]
            outcome.detail += " (previous paragraphs kept)"

    processed.mkdir(parents=True, exist_ok=True)
    order = {s.speech_id: s.order for s in m.speeches}
    tmp = out_path.with_suffix(".jsonl.tmp")
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        for sid in sorted(keep, key=lambda k: order.get(k, 0)):
            f.writelines(json.dumps(r, ensure_ascii=False) + "\n" for r in keep[sid])
    tmp.replace(out_path)  # atomic: readers never see a half-written file
    write_report(processed, m, outcomes)
    return outcomes


def write_report(processed: Path, m: Manifest, outcomes: dict[str, SpeechOutcome]) -> None:
    rows = ["# Ingest report (Phase 2: paragraphs)", "",
            ("| Speech | Status | Paragraphs | Last number | Across a page break | Headings | "
             "Amounts found | Lines before body | Annexure lines dropped |"),
            "|---|---|---:|---:|---:|---:|---:|---:|---:|"]
    notes: list[str] = []
    for speech in sorted(m.speeches, key=lambda s: s.order):
        o = outcomes.get(speech.speech_id)
        if o is None:
            continue
        if o.seg is None:
            rows.append(f"| {speech.label} | {o.status}: {o.detail} | | | | | | | |")
            continue
        rows.append(
            f"| {speech.label} | {o.status} | {o.paragraphs} | {o.last_para_no} | {o.multi_page} | "
            f"{o.headings} | {o.amounts} | {o.seg.skipped_before_body} | {o.seg.annexure_lines} |")
        for msg in o.checks.errors:
            notes.append(f"- **{speech.label} ERROR:** {msg}")
        for msg in o.checks.warnings:
            notes.append(f"- {speech.label}: {msg}")
        if o.seg.annexure_marker:
            notes.append(f"- {speech.label}: body ends before annexure marker "
                         f"\"{o.seg.annexure_marker}\"")
        if o.seg.part_markers:
            notes.append(f"- {speech.label}: part markers {', '.join(o.seg.part_markers)}")
        if o.seg.salutations:
            notes.append(f"- {speech.label}: {o.seg.salutations} salutation line(s) dropped")
        if o.seg.orphan_lines:
            notes.append(f"- {speech.label}: {len(o.seg.orphan_lines)} line(s) outside any "
                         f"paragraph dropped, first: {o.seg.orphan_lines[0]!r}")
    (processed / REPORT_FILE).write_text(
        "\n".join(rows + ["", *notes]) + "\n", encoding="utf-8")
