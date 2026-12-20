"""Read-only views built from the paragraphs already in memory: scheme graph and new-term discovery.

No models, no AI calls: plain counting, so it is cheap on the free host. Results are computed once and kept.
"""

from __future__ import annotations

import json
import re
import threading
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

from ..index.bm25 import STOPWORDS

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


def new_terms(paragraphs: list[dict], order: list[str], per_speech: int = 12, min_count: int = 2) -> dict:
    """Words a speech uses at least ``min_count`` times that no other speech uses at all."""
    by: dict[str, Counter] = {s: Counter() for s in order}
    first_para: dict[tuple[str, str], int] = {}
    for p in paragraphs:
        toks = [t for t in _WORD.findall(p["text"].lower()) if t not in STOPWORDS and t not in _FILLER]
        grams = set(toks)
        for g in grams:
            by[p["speech_id"]][g] += 1
            first_para.setdefault((p["speech_id"], g), p["para_no"])
    out: dict[str, list[dict]] = {}
    for s in order:
        others = Counter()
        for o in order:
            if o != s:
                others.update(by[o].keys())
        cand = [(g, n) for g, n in by[s].items() if n >= min_count and g not in others]
        cand.sort(key=lambda x: (-x[1], x[0]))
        taken: list[dict] = []
        for g, n in cand:
            if any(g in t["term"] or t["term"] in g for t in taken):
                continue
            taken.append({"term": g, "paragraphs": n, "example_para": first_para[(s, g)]})
            if len(taken) >= per_speech:
                break
        out[s] = taken
    return out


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
