"""Speech manifest: which speeches exist, which file is active, where it came from.

Stored as ``data/manifest.json`` (diffable in Git) plus ``data/sync_runs.jsonl`` (one line
per run). Writes are atomic (temp file + rename) so a crash never leaves half a file.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

IST = timezone(timedelta(hours=5, minutes=30))
BASE = "https://www.indiabudget.gov.in"

_FY = re.compile(r"^(\d{4})-(\d{2})$")


def now_iso() -> str:
    return datetime.now(IST).isoformat(timespec="seconds")


# ----------------------------------------------------------------------------- models


class Speech(BaseModel):
    speech_id: str
    label: str
    kind: Literal["full", "interim"]
    fiscal_year: str
    date_presented: date
    order: int = 0
    known_urls: list[str] = Field(default_factory=list)
    active_sha256: str | None = None
    inventory_sha256: str | None = None  # expected hash of the first downloaded copy
    last_checked_at: str | None = None
    in_window: bool = True


class FileRec(BaseModel):
    sha256: str
    speech_id: str
    source_url: str | None = None
    bytes: int
    http_last_modified: str | None = None
    http_etag: str | None = None
    downloaded_at: str
    pages: int
    text_chars: int
    status: Literal["active", "superseded", "rejected"] = "active"
    path: str  # posix path relative to the data directory


class Manifest(BaseModel):
    version: int = 1
    speeches: list[Speech]
    files: list[FileRec] = Field(default_factory=list)


# --------------------------------------------------------------------- fiscal years


def fy_start(fy: str) -> int:
    m = _FY.match(fy)
    if not m:
        raise ValueError(f"bad fiscal year: {fy!r}")
    return int(m.group(1))


def fy_next(fy: str) -> str:
    s = fy_start(fy) + 1
    return f"{s}-{(s + 1) % 100:02d}"


def compute_window(m: Manifest, years: int) -> None:
    """Mark the latest ``years`` financial years in_window; interim speeches count with their year."""
    if not m.speeches:
        return
    latest = max(fy_start(s.fiscal_year) for s in m.speeches)
    cutoff = latest - years + 1
    for s in m.speeches:
        s.in_window = fy_start(s.fiscal_year) >= cutoff


def renumber(m: Manifest) -> None:
    m.speeches.sort(key=lambda s: (s.date_presented, s.speech_id))
    for i, s in enumerate(m.speeches, start=1):
        s.order = i


# ------------------------------------------------------------------------------ seed

_SEED = [
    ("2022-23", "Budget 2022-23", "full", "2022-23", "2022-02-01",
     ["doc/bspeech/bs202223.pdf"],
     "9767a916bdc0596577659767b50da5c92929d1b9f5f835ae3769b954fcee8b84"),
    ("2023-24", "Budget 2023-24", "full", "2023-24", "2023-02-01",
     ["budget2023-24/doc/budget_speech.pdf"],
     "6e432b14989d83526ffff6dfae3571e19f9a4507522bca248ac33757ebcef245"),
    ("2024-25-interim", "Interim Budget 2024-25", "interim", "2024-25", "2024-02-01",
     ["doc/bspeech/bs2024_25(I).pdf"],
     "7eac22566244da39dd171d8655616247c15f9fe6424067e0ef9bec5304d23f62"),
    ("2024-25", "Budget 2024-25", "full", "2024-25", "2024-07-23",
     ["budget2024-25/doc/budget_speech.pdf"],
     "c50ea76c25d361c6854c26c013f0c96051c92d496bc0bcafdc19547271e85e0a"),
    ("2025-26", "Budget 2025-26", "full", "2025-26", "2025-02-01",
     ["doc/bspeech/bs2025_26.pdf"],
     "6448cfdea5152338a1134cae3cc98ca8941e8ebc1bfa8479e091e5a803a356b0"),
    ("2026-27", "Budget 2026-27", "full", "2026-27", "2026-02-01",
     ["doc/Budget_Speech.pdf"],
     "f874eeb4f4e6c1a3e50340c31ac76815d72a8777cc08c5ac4845701006fcc8fc"),
]


def seed_manifest(window_years: int = 5) -> Manifest:
    speeches = [
        Speech(
            speech_id=sid, label=label, kind=kind, fiscal_year=fy,
            date_presented=date.fromisoformat(d),
            known_urls=[f"{BASE}/{u}" for u in urls],
            inventory_sha256=sha,
        )
        for sid, label, kind, fy, d, urls, sha in _SEED
    ]
    m = Manifest(speeches=speeches)
    renumber(m)
    compute_window(m, window_years)
    return m


# ---------------------------------------------------------------------------- lookup


def speech_by_id(m: Manifest, speech_id: str) -> Speech | None:
    return next((s for s in m.speeches if s.speech_id == speech_id), None)


def file_by_sha(m: Manifest, sha: str) -> FileRec | None:
    return next((f for f in m.files if f.sha256 == sha), None)


def active_file(m: Manifest, speech_id: str) -> FileRec | None:
    return next((f for f in m.files if f.speech_id == speech_id and f.status == "active"), None)


def file_for_url(m: Manifest, url: str) -> FileRec | None:
    return next((f for f in m.files if f.source_url == url and f.status == "active"), None)


def remember_url(m: Manifest, speech: Speech, url: str) -> None:
    """Put ``url`` first in this speech's known URLs and remove it from every other speech."""
    for other in m.speeches:
        if other is not speech and url in other.known_urls:
            other.known_urls.remove(url)
    if url in speech.known_urls:
        speech.known_urls.remove(url)
    speech.known_urls.insert(0, url)


# ----------------------------------------------------------------------------- disk


def manifest_path(data_dir: Path) -> Path:
    return data_dir / "manifest.json"


def runs_path(data_dir: Path) -> Path:
    return data_dir / "sync_runs.jsonl"


def load_manifest(data_dir: Path, window_years: int = 5) -> Manifest:
    p = manifest_path(data_dir)
    if not p.exists():
        return seed_manifest(window_years)
    try:
        m = Manifest.model_validate_json(p.read_text(encoding="utf-8"))
    except Exception as exc:  # corrupted or merge-conflicted file: never guess
        raise ValueError(f"manifest {p} is unreadable ({exc}); fix or restore it from Git") from exc
    compute_window(m, window_years)  # the window size is configuration, not stored state
    return m


def save_manifest(m: Manifest, data_dir: Path) -> None:
    """Atomic write: temp file in the same folder, then rename over the target."""
    data_dir.mkdir(parents=True, exist_ok=True)
    text = json.dumps(json.loads(m.model_dump_json()), indent=2, ensure_ascii=False) + "\n"
    fd, tmp = tempfile.mkstemp(dir=data_dir, prefix=".manifest-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        os.replace(tmp, manifest_path(data_dir))
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def append_run(data_dir: Path, summary: dict) -> None:
    data_dir.mkdir(parents=True, exist_ok=True)
    with open(runs_path(data_dir), "a", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(summary, ensure_ascii=False) + "\n")
