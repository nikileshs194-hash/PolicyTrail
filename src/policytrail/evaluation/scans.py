"""Cached retrieval scans for many themes, so thresholds can be swept without re-running models.

A scan is the expensive part (retrieval + cross-encoder scoring). The cache stores only ids and
numbers; paragraph text is re-attached from the index. A cache entry is valid only for the same
index content, re-ranker model, expansion terms and candidate count.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from ..online.audit import TermHit
from ..online.expand import ExpandedTheme
from ..online.search import RetrievalEngine, ScoredParagraph, SpeechScan, fuse

CACHE_NAME = "retrieval_scans.json"


def _key(engine: RetrievalEngine, ex: ExpandedTheme) -> str:
    meta = engine.handle.meta
    blob = json.dumps([meta.get("content_digest"), engine.reranker.model_name, ex.canonical,
                       ex.terms, engine.cfg.retrieval.rerank_top_n,
                       engine.cfg.retrieval.rrf_k], ensure_ascii=False)
    return hashlib.sha256(blob.encode()).hexdigest()


def _dump(scans: list[SpeechScan]) -> list[dict]:
    return [{
        "speech_id": s.speech_id,
        "scored": [[p.id, p.score, p.rrf, p.ranks, p.via_audit] for p in s.scored],
        "hits": [[h.paragraph_id, h.term, h.matched, h.fuzzy] for h in s.term_hits]}
        for s in scans]


def _load(engine: RetrievalEngine, rows: list[dict]) -> list[SpeechScan]:
    scans = []
    for row in rows:
        paras = engine._by_speech[row["speech_id"]]
        by_id = {p["id"]: p for p in paras}
        scored = [ScoredParagraph(i, by_id[i]["para_no"], by_id[i]["part"], by_id[i]["section"],
                                  by_id[i]["text"], by_id[i]["page_start"], by_id[i]["page_end"],
                                  s, rrf, ranks, via) for i, s, rrf, ranks, via in row["scored"]]
        first = paras[0]
        hits = [TermHit(*h) for h in row["hits"]]
        fuse(scored, hits, engine.cfg.retrieval.lexical_bonus)
        scans.append(SpeechScan(row["speech_id"], first["label"], first["order"], first.get("date"),
                                scored, hits, len(paras)))
    return scans


def scans_for(engine: RetrievalEngine, themes: list[ExpandedTheme], data_dir: Path,
              progress=None) -> dict[str, list[SpeechScan]]:
    """{canonical theme name: scans for every speech}; computed once, then served from disk."""
    path = data_dir / "cache" / CACHE_NAME
    cache = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    out, dirty = {}, False
    for i, ex in enumerate(themes, 1):
        key = _key(engine, ex)
        if cache.get(ex.canonical, {}).get("key") != key:
            if progress:
                progress(f"scanning {ex.canonical} ({i}/{len(themes)})")
            cache[ex.canonical] = {"key": key, "scans": _dump(engine.scan(ex))}
            dirty = True
        out[ex.canonical] = _load(engine, cache[ex.canonical]["scans"])
    if dirty:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)
    return out
