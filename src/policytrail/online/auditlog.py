"""Audit log (NFR11): every refusal and every removed sentence, with the layer, rule and reason.

JSON lines in ``data/audit.jsonl``; when running on a host with no persistent disk (``RENDER`` set) the
same lines also go to stdout, where the platform keeps them.
"""

from __future__ import annotations

import json
import os
import sys
import threading
from datetime import UTC, datetime
from pathlib import Path


class AuditLog:
    def __init__(self, path: Path | None, index_version: str | None = None, stdout: bool | None = None):
        self.path, self.index_version = path, index_version
        self.stdout = bool(os.environ.get("RENDER")) if stdout is None else stdout
        self._lock = threading.Lock()
        self.entries: list[dict] = []        # kept in memory too (tests, report)

    def log(self, layer: str, rule: str, theme: str | None, removed: str, reason: str,
            model: str | None = None) -> dict:
        entry = {"time": datetime.now(UTC).isoformat(timespec="seconds"),
                 "index_version": self.index_version, "theme": theme, "layer": layer, "rule": rule,
                 "model": model, "removed": removed, "reason": reason}
        line = json.dumps(entry, ensure_ascii=False)
        with self._lock:
            self.entries.append(entry)
            if self.path is not None:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                with open(self.path, "a", encoding="utf-8", newline="\n") as f:
                    f.write(line + "\n")
            if self.stdout:
                print(line, file=sys.stdout, flush=True)
        return entry
