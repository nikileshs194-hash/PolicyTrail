"""The sync run: discover -> HEAD -> (download -> validate -> identify -> classify) -> manifest.

Implements ARCH 4.2. A run never breaks what already works: on any failure the last good
copy stays active, and nothing is written in a dry run.
"""

from __future__ import annotations

import os
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path

from ..settings import Settings
from .detect import head_vs_file
from .discover import (
    Link,
    extract_links,
    extract_year_start,
    next_fiscal_year,
    speech_pdf_links,
    year_folder_url,
)
from .download import store_raw, validate_pdf
from .http import Forbidden, HeadInfo, HttpFailure, PoliteClient, TooLarge, sha256_file
from .manifest import (
    FileRec,
    Manifest,
    Speech,
    active_file,
    append_run,
    compute_window,
    file_by_sha,
    file_for_url,
    fy_start,
    load_manifest,
    now_iso,
    remember_url,
    renumber,
    save_manifest,
    speech_by_id,
)

STALE_LOCK_SECONDS = 6 * 3600
FORBIDDEN_HELP = (
    "The site refused automated access (HTTP 403). The last good copies are kept. Download the "
    "PDF in a browser and drop it into data/inbox/; the next run will pick it up."
)


class RunLocked(Exception):
    """Another sync run is active."""


@contextmanager
def run_lock(data_dir: Path) -> Iterator[None]:
    """One run at a time: exclusive-create a lock file; stale locks (> 6 h) are replaced."""
    data_dir.mkdir(parents=True, exist_ok=True)
    lock = data_dir / ".sync.lock"
    if lock.exists() and time.time() - lock.stat().st_mtime > STALE_LOCK_SECONDS:
        lock.unlink(missing_ok=True)
    try:
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError as exc:
        raise RunLocked("another sync run is already active") from exc
    try:
        os.write(fd, str(os.getpid()).encode())
        os.close(fd)
        yield
    finally:
        lock.unlink(missing_ok=True)


@dataclass
class RunSummary:
    run_id: str
    trigger: str
    started_at: str
    dry_run: bool = False
    finished_at: str = ""
    candidates_found: int = 0
    unchanged: int = 0
    new: int = 0
    updated: int = 0
    same_hash: int = 0
    rejected: list[dict] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    would_download: list[str] = field(default_factory=list)
    skipped_outside_window: int = 0
    marked_for_ingestion: list[str] = field(default_factory=list)
    http_requests: int = 0
    status: str = "no-change"

    def to_dict(self) -> dict:
        d = asdict(self)
        d["rejected_count"] = len(self.rejected)
        d["error_count"] = len(self.errors)
        return d

    def render(self) -> str:
        lines = [
            f"Sync run {self.run_id} ({self.trigger}{', dry run' if self.dry_run else ''})",
            f"  candidates found : {self.candidates_found}",
            f"  unchanged        : {self.unchanged}",
            f"  new              : {self.new}",
            f"  updated          : {self.updated}",
            f"  same file again  : {self.same_hash}",
            f"  rejected         : {len(self.rejected)}",
            f"  errors           : {len(self.errors)}",
            f"  http requests    : {self.http_requests}",
            f"  status           : {self.status}",
        ]
        if self.would_download:
            lines.append("  would download (dry run):")
            lines += [f"    - {u}" for u in self.would_download]
        for r in self.rejected:
            lines.append(f"  REJECTED {r.get('url') or r.get('file')}: {r['reason']}")
        for w in self.warnings:
            lines.append(f"  warning: {w}")
        for e in self.errors:
            lines.append(f"  ERROR: {e}")
        if self.marked_for_ingestion:
            lines.append("  marked for ingestion: " + ", ".join(self.marked_for_ingestion))
        return "\n".join(lines)


class _Abort(Exception):
    """Stop the network phase (the site keeps refusing us)."""


class SyncEngine:
    def __init__(
        self,
        data_dir: Path,
        settings: Settings,
        client: PoliteClient | None = None,
        clock: Callable[[], str] = now_iso,
    ) -> None:
        self.data_dir = Path(data_dir)
        self.cfg = settings
        self.clock = clock
        self.client = client or PoliteClient(
            user_agent=settings.sync.user_agent,
            delay_seconds=settings.sync.request_delay_seconds,
            max_retries=settings.sync.max_retries,
        )
        self.m: Manifest = None  # type: ignore[assignment]
        self.s: RunSummary = None  # type: ignore[assignment]
        self._forbidden_streak = 0
        self._counter = 0

    # ================================================================== public API
    def run(self, *, dry_run: bool = False, trigger: str = "manual") -> RunSummary:
        with run_lock(self.data_dir):
            self.m = load_manifest(self.data_dir, self.cfg.window.financial_years)
            start = self.clock()
            self.s = RunSummary(run_id=start, trigger=trigger, started_at=start, dry_run=dry_run)
            self._forbidden_streak = 0
            if not dry_run:
                self._process_inbox()
            try:
                self._network_phase(dry_run)
            except _Abort:
                self.s.warnings.append(FORBIDDEN_HELP)
            return self._finish(dry_run)

    def import_local(self) -> RunSummary:
        """Register PDFs sitting loose in data/raw/ and move them into raw/<speech_id>/<sha>.pdf."""
        with run_lock(self.data_dir):
            self.m = load_manifest(self.data_dir, self.cfg.window.financial_years)
            start = self.clock()
            self.s = RunSummary(run_id=start, trigger="import-local", started_at=start)
            for pdf in sorted((self.data_dir / "raw").glob("*.pdf")):
                sha = sha256_file(pdf)
                v = validate_pdf(pdf, None, self.cfg.ingestion)
                if not v.ok:
                    self.s.rejected.append({"file": pdf.name, "reason": v.reason})
                    continue
                ident = v.identity
                seeded = speech_by_id(self.m, ident.speech_id)
                if (
                    seeded and seeded.inventory_sha256 and not seeded.active_sha256
                    and sha != seeded.inventory_sha256
                ):
                    self.s.rejected.append({
                        "file": pdf.name,
                        "reason": f"SHA-256 {sha[:12]}... differs from the recorded inventory "
                                  f"{seeded.inventory_sha256[:12]}...; not imported",
                    })
                    continue
                self._apply_file(
                    pdf, sha, v, source_url=None, last_modified=None, etag=None,
                    downloaded_at=datetime.fromtimestamp(pdf.stat().st_mtime).astimezone().isoformat(
                        timespec="seconds"),
                )
            return self._finish(False)

    # =================================================================== finishing
    def _finish(self, dry_run: bool) -> RunSummary:
        s = self.s
        s.http_requests = self.client.requests_made
        s.finished_at = self.clock()
        succeeded = s.unchanged + s.new + s.updated + s.same_hash
        if dry_run:
            s.status = "dry-run"
        elif s.errors and succeeded == 0:
            s.status = "failed"
        elif s.errors:
            s.status = "partial"
        elif s.new or s.updated:
            s.status = "changes"
        else:
            s.status = "no-change"
        if not dry_run:
            compute_window(self.m, self.cfg.window.financial_years)
            renumber(self.m)
            save_manifest(self.m, self.data_dir)
            append_run(self.data_dir, s.to_dict())
        return s

    # ============================================================== network phase
    def _network_phase(self, dry_run: bool) -> None:
        base = self.cfg.sync.base_url.rstrip("/") + "/"
        discovered: list[tuple[Link, str]] = []
        for page in self.cfg.sync.discovery_pages:
            url = base + page
            try:
                html = self.client.get_text(url)
                self._forbidden_streak = 0
            except Forbidden:
                self._on_forbidden(url)
                continue
            except HttpFailure as exc:
                self.s.errors.append(str(exc))
                continue
            source = "home" if page.startswith("index") else "archive"
            discovered += [(link, source) for link in speech_pdf_links(extract_links(html, url))]

        # 1) every known speech: first working known URL wins; per-year folder as fallback
        for speech in sorted(self.m.speeches, key=lambda sp: sp.order):
            urls = list(speech.known_urls)
            if speech.kind == "full":
                urls.append(year_folder_url(base, self.cfg.sync.year_folder_pattern,
                                            speech.fiscal_year))
            if not any(self._check_url(u, speech, dry_run) == "ok" for u in dict.fromkeys(urls)):
                self.s.warnings.append(
                    f"{speech.label}: no working URL this run; last good copy kept")

        # 2) the next fiscal year's folder (a new speech appears here first)
        latest_fy = max((sp.fiscal_year for sp in self.m.speeches), key=fy_start)
        nxt = year_folder_url(base, self.cfg.sync.year_folder_pattern, next_fiscal_year(latest_fy))
        self._check_url(nxt, None, dry_run, quiet_missing=True)

        # 3) other speech links found on the pages (archive links in the window, any home link)
        known = {u for sp in self.m.speeches for u in sp.known_urls}
        cutoff = min((fy_start(sp.fiscal_year) for sp in self.m.speeches if sp.in_window),
                     default=0)
        seen: set[str] = set(known) | {nxt}
        for link, source in discovered:
            if link.url in seen:
                continue
            seen.add(link.url)
            year = extract_year_start(link.url, link.text)
            if source == "archive" and (year is None or year < cutoff):
                self.s.skipped_outside_window += 1
                continue
            self._check_url(link.url, None, dry_run, broken_is_warning=True)

    def _on_forbidden(self, url: str) -> None:
        self._forbidden_streak += 1
        self.s.errors.append(f"HTTP 403 (refused) for {url}")
        if self._forbidden_streak >= 2:
            raise _Abort

    def _check_url(
        self,
        url: str,
        speech: Speech | None,
        dry_run: bool,
        *,
        quiet_missing: bool = False,
        broken_is_warning: bool = False,
    ) -> str:
        """HEAD one URL and act on it. Returns 'ok', 'missing' or 'error'."""
        try:
            head = self.client.head(url)
            self._forbidden_streak = 0
        except Forbidden:
            self._on_forbidden(url)
            return "error"
        except HttpFailure as exc:
            self.s.errors.append(str(exc))
            return "error"

        if head.status != 200:
            if broken_is_warning or (not quiet_missing and speech is None):
                self.s.warnings.append(f"broken link (HTTP {head.status}): {url}")
            return "missing"
        if head.content_type and not any(
            t in head.content_type.lower() for t in ("pdf", "octet-stream")
        ):
            self.s.rejected.append({"url": url, "reason": f"content type {head.content_type!r}"})
            return "missing"

        self.s.candidates_found += 1
        rec = file_for_url(self.m, url)
        if rec is None and speech is not None and url in speech.known_urls:
            # files imported from disk have no source URL: compare with the speech's active copy
            rec = active_file(self.m, speech.speech_id)
        if rec is not None:
            verdict = head_vs_file(head, rec)
            if verdict.unchanged:
                self.s.unchanged += 1
                if speech is not None:
                    speech.last_checked_at = self.clock()
                if verdict.learn_metadata and not dry_run:
                    rec.http_last_modified = rec.http_last_modified or head.last_modified
                    rec.http_etag = rec.http_etag or head.etag
                return "ok"
        if dry_run:
            self.s.would_download.append(url)
            return "ok"
        self._download_and_apply(url, head)
        return "ok"

    # =================================================== download / apply / inbox
    def _staging_path(self) -> Path:
        self._counter += 1
        return self.data_dir / "staging" / f"download_{self._counter}.pdf"

    def _download_and_apply(self, url: str, head: HeadInfo) -> None:
        staging = self._staging_path()
        try:
            got = self.client.download(url, staging, self.cfg.ingestion.max_bytes)
        except Forbidden:
            self._on_forbidden(url)
            return
        except (HttpFailure, TooLarge) as exc:
            self.s.errors.append(str(exc))
            return
        v = validate_pdf(staging, got.content_type, self.cfg.ingestion)
        if not v.ok:
            self.s.rejected.append({"url": url, "reason": v.reason})
            staging.unlink(missing_ok=True)
            return
        self._apply_file(
            staging, got.sha256, v, source_url=url, last_modified=got.last_modified or head.last_modified,
            etag=got.etag or head.etag, downloaded_at=self.clock(),
        )

    def _apply_file(
        self,
        path: Path,
        sha: str,
        v,
        *,
        source_url: str | None,
        last_modified: str | None,
        etag: str | None,
        downloaded_at: str,
    ) -> str:
        """Classify a validated file (new / updated / same) and record it in the manifest."""
        ident = v.identity
        speech = speech_by_id(self.m, ident.speech_id)
        existing = file_by_sha(self.m, sha)

        # SAME: this exact file is already the active copy (re-upload or second URL)
        if existing is not None and existing.status == "active":
            existing.http_last_modified = last_modified or existing.http_last_modified
            existing.http_etag = etag or existing.http_etag
            if speech and source_url:
                remember_url(self.m, speech, source_url)
            path.unlink(missing_ok=True)
            self.s.same_hash += 1
            return "same"

        if speech is not None and speech.date_presented != ident.date:
            self.s.warnings.append(
                f"{speech.label}: title-page date {ident.date} differs from manifest "
                f"{speech.date_presented}")

        rel = store_raw(self.data_dir, path, ident.speech_id, sha)
        previous = active_file(self.m, ident.speech_id)
        if previous is not None:
            previous.status = "superseded"

        if existing is not None:  # an older version came back: re-activate it
            existing.status = "active"
            existing.http_last_modified = last_modified or existing.http_last_modified
            existing.http_etag = etag or existing.http_etag
        else:
            self.m.files.append(FileRec(
                sha256=sha, speech_id=ident.speech_id, source_url=source_url,
                bytes=(self.data_dir / rel).stat().st_size,
                http_last_modified=last_modified, http_etag=etag,
                downloaded_at=downloaded_at, pages=v.pages, text_chars=v.text_chars,
                status="active", path=rel,
            ))

        if speech is None:
            speech = Speech(
                speech_id=ident.speech_id, label=ident.label, kind=ident.kind,
                fiscal_year=ident.fiscal_year, date_presented=ident.date,
            )
            self.m.speeches.append(speech)
        speech.active_sha256 = sha
        speech.last_checked_at = self.clock()
        if source_url:
            remember_url(self.m, speech, source_url)
        if ident.speech_id not in self.s.marked_for_ingestion:
            self.s.marked_for_ingestion.append(ident.speech_id)

        if previous is None:
            self.s.new += 1
            return "new"
        self.s.updated += 1
        return "updated"

    def _process_inbox(self) -> None:
        """Files dropped in data/inbox/ (manual download after an HTTP 403) go through the same
        validation and classification as downloads."""
        inbox = self.data_dir / "inbox"
        rejected_dir = inbox / "_rejected"
        for pdf in sorted(inbox.glob("*.pdf")) if inbox.exists() else []:
            sha = sha256_file(pdf)
            v = validate_pdf(pdf, None, self.cfg.ingestion)
            if not v.ok:
                rejected_dir.mkdir(exist_ok=True)
                os.replace(pdf, rejected_dir / pdf.name)
                self.s.rejected.append({"file": f"inbox/{pdf.name}", "reason": v.reason})
                continue
            self._apply_file(
                pdf, sha, v, source_url=None, last_modified=None, etag=None,
                downloaded_at=self.clock(),
            )
