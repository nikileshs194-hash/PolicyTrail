"""Theme atlas (A21): a retrieval-only run for every dictionary theme x every speech, stored in the
index version so the heatmap is served with zero LLM calls and zero retrieval at request time."""

from __future__ import annotations

import json
import time

from ..online.expand import expand_theme, load_themes
from ..online.search import RetrievalEngine

ATLAS_FILE = "atlas.json"


def build_atlas(engine: RetrievalEngine, progress=None) -> dict:
    themes = load_themes()
    names = list(dict.fromkeys(e.name for e in themes.values()))
    speeches = engine.handle.speech_ids()
    labels = {s: engine._by_speech[s][0]["label"] for s in speeches}
    rows = []
    t0 = time.perf_counter()
    for i, name in enumerate(names, 1):
        if progress:
            progress(f"atlas {name} ({i}/{len(names)})")
        res = engine.run(expand_theme(name, themes))
        rows.append({
            "theme": name,
            "cells": {s.speech_id: {"status": s.status, "confidence": s.confidence,
                                     "paragraphs": len(s.paragraphs),
                                     "top": [p.para_no for p in s.paragraphs[:3]]}
                      for s in res.speeches}})
    return {"index_version": engine.handle.version, "speeches": [
        {"speech_id": s, "label": labels[s], "order": engine._by_speech[s][0]["order"]} for s in speeches],
        "themes": rows, "seconds": round(time.perf_counter() - t0, 1)}


def save_atlas(handle, atlas: dict) -> None:
    (handle.path / ATLAS_FILE).write_text(json.dumps(atlas, ensure_ascii=False), encoding="utf-8")


def load_atlas(handle) -> dict:
    path = handle.path / ATLAS_FILE
    if not path.exists():
        return {"error": "atlas not built: run `policytrail atlas`", "themes": [], "speeches": []}
    return json.loads(path.read_text(encoding="utf-8"))
