"""Read-only views built from the paragraphs already in memory: scheme graph and new-term discovery.

No models, no AI calls: plain counting, so it is cheap on the free host. Results are computed once and kept.
"""

from __future__ import annotations

import json
import re
import threading
from datetime import UTC, datetime
from pathlib import Path

_WORD = re.compile(r"[a-z][a-z\-]{3,}")
_LOCK = threading.Lock()
_FILLER = {"also", "shall", "will", "would", "year", "years", "crore", "lakh", "per", "cent", "government",
           "proposed", "propose", "announce", "announced", "scheme", "support", "sector", "development",
           "provide", "provided", "being", "have", "been", "these", "those", "their", "which", "other",
           "more", "most", "such", "over", "under", "into", "from", "this", "that", "with", "than", "rupees",
           "percent", "accordingly", "ways", "route", "budget", "speech", "madam", "sir", "mr", "ms", "minister"}


def scheme_graph(graph, order: list[str]) -> list[dict]:
    """Every named scheme with the paragraphs naming it, per speech, oldest first."""
    rows = []
    for name, by in graph.mentions.items():
        speeches = [s for s in order if s in by]
        if not speeches:
            continue
        rows.append({"scheme": name, "first_in": speeches[0], "speeches": speeches,
                     "paragraphs": {s: sorted(by[s]) for s in speeches},
                     "total": sum(len(by[s]) for s in speeches)})
    rows.sort(key=lambda r: (-len(r["speeches"]), -r["total"], r["scheme"]))
    return rows


def save_feedback(path: Path | None, entry: dict) -> None:
    line = json.dumps(entry, ensure_ascii=False)
    with _LOCK:
        if path is not None:
            path.parent.mkdir(parents=True, exist_ok=True)
            with open(path, "a", encoding="utf-8", newline="\n") as f:
                f.write(line + "\n")
        print(line, flush=True)       # also on the platform log, where a host has no disk


def feedback_entry(question: str, theme: str | None, helpful: bool, note: str, index_version: str) -> dict:
    return {"time": datetime.now(UTC).isoformat(timespec="seconds"), "index_version": index_version,
            "question": question[:200], "theme": (theme or "")[:120], "helpful": helpful, "note": note[:300],
            "kind": "feedback"}
