"""Phase 1 ingestion: parse + clean every speech marked for ingestion.

Writes ``data/processed/<speech_id>.lines.jsonl`` (one JSON object per clean line), a state file
so unchanged speeches are skipped next time, and ``clean_report.md``. Output is deterministic:
the same PDF always gives byte-identical lines.
"""

from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path

from ..sync.manifest import Manifest, Speech, active_file, load_manifest
from .clean import CleanStats, clean_lines
from .parse import parse_pdf

CLEAN_VERSION = 2  # bump when cleaning rules change: stored lines are then rebuilt (2 = ordinals)
STATE_FILE = "_state.json"
STATS_FILE = "_stats.json"


def _state(processed: Path) -> dict[str, str]:
    p = processed / STATE_FILE
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def write_lines(path: Path, lines) -> None:
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.writelines(json.dumps({
                "page": c.page, "page_end": c.page_end, "y": c.y, "x0": c.x0, "size": c.size,
                "bold": c.bold, "lead_bold": c.lead_bold, "text": c.text,
            }, ensure_ascii=False) + "\n" for c in lines)


def clean_speech(data_dir: Path, m: Manifest, speech: Speech) -> CleanStats:
    rec = active_file(m, speech.speech_id)
    if rec is None:
        raise FileNotFoundError(f"{speech.speech_id}: no active PDF in the manifest")
    raw, pages = parse_pdf(data_dir / rec.path)
    lines, stats = clean_lines(raw, pages)
    processed = data_dir / "processed"
    processed.mkdir(parents=True, exist_ok=True)
    write_lines(processed / f"{speech.speech_id}.lines.jsonl", lines)
    return stats


def run_clean(
    data_dir: Path,
    window_years: int = 5,
    speech_ids: list[str] | None = None,
    force: bool = False,
    include_out_of_window: bool = False,
) -> dict[str, CleanStats | str]:
    """Clean every speech whose active PDF changed since the last run. Returns stats by speech."""
    m = load_manifest(data_dir, window_years)
    processed = data_dir / "processed"
    state = _state(processed)
    results: dict[str, CleanStats | str] = {}
    for speech in sorted(m.speeches, key=lambda s: s.order):
        if speech_ids and speech.speech_id not in speech_ids:
            continue
        if not include_out_of_window and not speech.in_window:
            results[speech.speech_id] = "skipped (outside the five-year window)"
            continue
        if not speech.active_sha256:
            results[speech.speech_id] = "skipped (no PDF yet)"
            continue
        stamp = f"{speech.active_sha256}:v{CLEAN_VERSION}"
        if not force and state.get(speech.speech_id) == stamp and (
            processed / f"{speech.speech_id}.lines.jsonl"
        ).exists():
            results[speech.speech_id] = "unchanged (already cleaned)"
            continue
        results[speech.speech_id] = clean_speech(data_dir, m, speech)
        state[speech.speech_id] = stamp
    processed.mkdir(parents=True, exist_ok=True)
    (processed / STATE_FILE).write_text(
        json.dumps(state, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    # keep the stats of speeches that were skipped this time, so the report stays complete
    stats_path = processed / STATS_FILE
    saved = json.loads(stats_path.read_text(encoding="utf-8")) if stats_path.exists() else {}
    for sid, r in results.items():
        if isinstance(r, CleanStats):
            saved[sid] = asdict(r)
    stats_path.write_text(json.dumps(saved, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    merged = {
        sid: (r if isinstance(r, CleanStats) or sid not in saved else CleanStats(**saved[sid]))
        for sid, r in results.items()
    }
    write_report(processed, m, merged)
    return results


def write_report(processed: Path, m: Manifest, results: dict[str, CleanStats | str]) -> None:
    rows = ["# Cleaning report (Phase 1)", "",
            ("| Speech | Raw lines | Clean lines | Page numbers removed | Header/footer removed | "
            "Split word, hyphen dropped | Split word, hyphen kept | Rupee signs repaired | "
            "Bullet glyphs mapped | Lines still ending in '-' |"),
            "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    notes = []
    for speech in sorted(m.speeches, key=lambda s: s.order):
        r = results.get(speech.speech_id)
        if isinstance(r, CleanStats):
            rows.append(
                f"| {speech.label} | {r.raw_lines} | {r.clean_lines} | {r.page_numbers_removed} | "
                f"{r.header_footer_removed} | {r.hyphen_joined} | {r.hyphen_kept} | "
                f"{r.rupee_glyphs_repaired} | {r.private_use_mapped} | {r.dangling_hyphens} |")
            if r.header_footer_patterns:
                notes.append(f"- {speech.label}: repeated header/footer patterns removed: "
                             f"{r.header_footer_patterns}")
            if r.private_use_dropped:
                notes.append(f"- {speech.label}: {r.private_use_dropped} unknown private-use "
                             "characters dropped")
        elif r is not None:
            rows.append(f"| {speech.label} | {r} | | | | | | | | |")
    (processed / "clean_report.md").write_text(
        "\n".join(rows + [""] + notes) + "\n", encoding="utf-8")


def stats_dict(s: CleanStats) -> dict:
    return asdict(s)
