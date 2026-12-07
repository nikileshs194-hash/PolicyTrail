"""Validate a downloaded PDF, identify which speech it is, and store it by hash.

Identity comes from the **title page**, never from the filename or URL (ARCH P2).
"""

from __future__ import annotations

import re
import shutil
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

import pymupdf

from ..settings import IngestionSettings

_TITLE = re.compile(r"(INTERIM\s+)?BUDGET\s+(\d{4})\s*-\s*(\d{4})", re.IGNORECASE)
_DATE = re.compile(r"\b([A-Za-z]{3,9})\s+(\d{1,2}),\s*(\d{4})\b")


@dataclass
class Identity:
    speech_id: str
    kind: str  # "full" | "interim"
    fiscal_year: str
    label: str
    date: date | None


@dataclass
class Validation:
    ok: bool
    reason: str = ""
    pages: int = 0
    text_chars: int = 0
    identity: Identity | None = None


def identify_speech(doc: pymupdf.Document) -> Identity | None:
    """Read 'BUDGET 2025-2026' / 'INTERIM BUDGET 2024-2025' and the date from the title page."""
    if len(doc) == 0:
        return None
    text = doc[0].get_text()
    m = _TITLE.search(text)
    if not m:
        return None
    start, end = int(m.group(2)), int(m.group(3))
    if end != start + 1:
        return None
    fy = f"{start}-{end % 100:02d}"
    interim = bool(m.group(1))
    presented = None
    for dm in _DATE.finditer(text):
        try:
            presented = datetime.strptime(f"{dm.group(1)} {dm.group(2)} {dm.group(3)}", "%B %d %Y").date()
            break
        except ValueError:
            continue
    return Identity(
        speech_id=f"{fy}-interim" if interim else fy,
        kind="interim" if interim else "full",
        fiscal_year=fy,
        label=f"{'Interim ' if interim else ''}Budget {fy}",
        date=presented,
    )


def validate_pdf(path: Path, content_type: str | None, cfg: IngestionSettings) -> Validation:
    """Checks from ARCH 4.6, cheapest first. Returns the reason on failure."""
    size = path.stat().st_size
    if size < cfg.min_bytes:
        return Validation(False, f"file too small ({size} bytes, minimum {cfg.min_bytes})")
    if size > cfg.max_bytes:
        return Validation(False, f"file too large ({size} bytes, maximum {cfg.max_bytes})")
    if content_type and not any(t in content_type.lower() for t in ("pdf", "octet-stream")):
        return Validation(False, f"content type is {content_type!r}, not a PDF")
    with open(path, "rb") as f:
        if f.read(5) != b"%PDF-":
            return Validation(False, "file does not start with %PDF")
    try:
        doc = pymupdf.open(path)
    except (RuntimeError, ValueError, OSError) as exc:  # pymupdf.FileDataError is a RuntimeError
        return Validation(False, f"PDF cannot be opened: {exc}")
    try:
        pages = len(doc)
        if pages < cfg.min_pages:
            return Validation(False, f"only {pages} pages (minimum {cfg.min_pages})", pages=pages)
        chars = sum(len(p.get_text()) for p in doc)
        if chars < cfg.min_text_chars:
            return Validation(
                False,
                f"only {chars} text characters; likely a scanned image (OCR is out of scope)",
                pages=pages, text_chars=chars,
            )
        ident = identify_speech(doc)
        if ident is None:
            return Validation(False, "title page not recognised", pages=pages, text_chars=chars)
        if ident.date is None:
            return Validation(False, "presentation date not found on title page",
                              pages=pages, text_chars=chars)
        return Validation(True, pages=pages, text_chars=chars, identity=ident)
    finally:
        doc.close()


def store_raw(data_dir: Path, src: Path, speech_id: str, sha256: str) -> str:
    """Move ``src`` to data/raw/<speech_id>/<sha256>.pdf; return the path relative to data/."""
    rel = f"raw/{speech_id}/{sha256}.pdf"
    dest = data_dir / rel
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists():
        src.unlink(missing_ok=True)  # identical bytes already stored
    else:
        shutil.move(str(src), str(dest))
    return rel
