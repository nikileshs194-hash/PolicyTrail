"""Index versions: ``data/indexes/v-YYYYMMDD-n/`` folders and the one-line ``ACTIVE`` pointer.

Publishing = writing the pointer (atomically). Rolling back = pointing it at the previous version.
Old versions are kept (the last ``keep_versions``) so a bad month can be undone with one command.
"""

from __future__ import annotations

import json
import re
import shutil
from datetime import date
from pathlib import Path

ACTIVE_FILE = "ACTIVE"
_NAME = re.compile(r"^v-(\d{8})-(\d+)$")


class VersionError(Exception):
    pass


def indexes_dir(data_dir: Path) -> Path:
    return data_dir / "indexes"


def _sort_key(name: str) -> tuple[str, int]:
    m = _NAME.match(name)
    return (m.group(1), int(m.group(2))) if m else ("", 0)


def is_complete(path: Path) -> bool:
    """A version is complete only when every part is present (version.json is written last)."""
    return all((path / f).exists() for f in (
        "version.json", "paragraphs.parquet", "bm25.pkl", "qdrant"))


def list_versions(data_dir: Path) -> list[str]:
    root = indexes_dir(data_dir)
    if not root.exists():
        return []
    names = [p.name for p in root.iterdir() if p.is_dir() and _NAME.match(p.name)
             and is_complete(p)]
    return sorted(names, key=_sort_key)


def next_version_name(data_dir: Path, today: date | None = None) -> str:
    stamp = (today or date.today()).strftime("%Y%m%d")
    root = indexes_dir(data_dir)
    taken = [int(m.group(2)) for p in (root.iterdir() if root.exists() else [])
             if (m := _NAME.match(p.name)) and m.group(1) == stamp]
    return f"v-{stamp}-{max(taken, default=0) + 1}"


def active_version(data_dir: Path) -> str | None:
    p = indexes_dir(data_dir) / ACTIVE_FILE
    if not p.exists():
        return None
    name = p.read_text(encoding="utf-8").strip()
    return name or None


def read_version_json(data_dir: Path, version: str) -> dict:
    return json.loads((indexes_dir(data_dir) / version / "version.json").read_text(encoding="utf-8"))


def publish(data_dir: Path, version: str) -> None:
    if not _NAME.match(version) or not is_complete(indexes_dir(data_dir) / version):
        raise VersionError(f"{version!r} is not a complete index version")
    root = indexes_dir(data_dir)
    tmp = root / (ACTIVE_FILE + ".tmp")
    tmp.write_text(version + "\n", encoding="utf-8", newline="\n")
    tmp.replace(root / ACTIVE_FILE)


def rollback(data_dir: Path) -> str:
    """Point ACTIVE at the version before the current one and return its name."""
    versions = list_versions(data_dir)
    current = active_version(data_dir)
    if current not in versions:
        raise VersionError("no active version to roll back from")
    i = versions.index(current)
    if i == 0:
        raise VersionError(f"{current} is the oldest kept version; nothing to roll back to")
    publish(data_dir, versions[i - 1])
    return versions[i - 1]


def prune(data_dir: Path, keep: int) -> list[str]:
    """Delete the oldest complete versions beyond ``keep``; never the active one."""
    versions = list_versions(data_dir)
    active = active_version(data_dir)
    removable = [v for v in versions[:-keep] if v != active] if keep > 0 else []
    for v in removable:
        shutil.rmtree(indexes_dir(data_dir) / v)
    return removable
