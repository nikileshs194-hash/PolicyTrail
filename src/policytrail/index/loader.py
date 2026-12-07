"""Read side of the index: opens whichever version ``ACTIVE`` names.

This is the stub that Phase 4 (retrieval) and the API build on: it never builds anything and never
looks at a version that is not the active one.
"""

from __future__ import annotations

import json
import threading
from dataclasses import dataclass, field
from pathlib import Path

from .bm25 import KeywordIndex
from .vectordb import open_qdrant
from .versions import VersionError, active_version, indexes_dir, is_complete, read_version_json


class IndexNotReady(Exception):
    pass


@dataclass
class IndexHandle:
    version: str
    path: Path
    meta: dict
    paragraphs: list[dict]
    keyword: KeywordIndex
    by_id: dict[str, dict] = field(default_factory=dict)
    _qdrant: object | None = None
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def qdrant(self):
        """Embedded Qdrant client (opened on first use; call ``close`` when done)."""
        with self._lock:  # several speeches are searched in parallel threads
            if self._qdrant is None:
                self._qdrant = open_qdrant(self.path / "qdrant")
            return self._qdrant

    def close(self) -> None:
        if self._qdrant is not None:
            self._qdrant.close()
            self._qdrant = None

    def speech_ids(self) -> list[str]:
        return sorted({p["speech_id"] for p in self.paragraphs},
                      key=lambda s: next(p["order"] for p in self.paragraphs if p["speech_id"] == s))


def load_paragraphs(path: Path) -> list[dict]:
    import pyarrow.parquet as pq

    rows = pq.read_table(path / "paragraphs.parquet").to_pylist()
    for r in rows:
        r["amounts"] = json.loads(r.pop("amounts_json"))
    return rows


def load_active_index(data_dir: Path) -> IndexHandle:
    version = active_version(data_dir)
    if version is None:
        raise IndexNotReady("no ACTIVE index: run `policytrail index` first")
    path = indexes_dir(data_dir) / version
    if not is_complete(path):
        raise VersionError(f"ACTIVE names {version} but that version is missing or incomplete")
    paragraphs = load_paragraphs(path)
    return IndexHandle(
        version=version, path=path, meta=read_version_json(data_dir, version),
        paragraphs=paragraphs, keyword=KeywordIndex.load(path / "bm25.pkl"),
        by_id={p["id"]: p for p in paragraphs})
