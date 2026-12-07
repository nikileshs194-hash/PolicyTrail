"""Phase 3 driver: ``paragraphs.jsonl`` -> a versioned index (vectors + BM25), published last.

The new version is assembled in a hidden temp folder, checked (every paragraph has exactly one
vector and appears once in its speech's BM25), and only then renamed into place and published.
A failed build leaves the active version untouched.
"""

from __future__ import annotations

import hashlib
import json
import shutil
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from ..settings import Settings
from ..sync.manifest import load_manifest, now_iso
from .bm25 import KeywordIndex
from .embed import Embedder, EmbeddingCache, EmbedStats, FastEmbedder, embed_key, embed_records
from .vectordb import build_qdrant
from .versions import (
    active_version,
    indexes_dir,
    next_version_name,
    prune,
    publish,
    read_version_json,
)

REQUIRED = ("id", "speech_id", "label", "order", "para_no", "part", "text", "context_text",
            "text_hash", "page_start", "page_end")


class IndexBuildError(Exception):
    pass


@dataclass
class BuildResult:
    status: str                      # "built" | "unchanged"
    version: str
    published: bool
    digest: str
    counts: dict[str, int] = field(default_factory=dict)
    stats: EmbedStats = field(default_factory=EmbedStats)
    pruned: list[str] = field(default_factory=list)


def read_paragraphs(data_dir: Path) -> list[dict]:
    path = data_dir / "processed" / "paragraphs.jsonl"
    if not path.exists():
        raise IndexBuildError("data/processed/paragraphs.jsonl is missing: run `policytrail ingest`")
    records = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x]
    if not records:
        raise IndexBuildError("paragraphs.jsonl is empty: no speech passed the Phase 2 checks")
    seen: set[str] = set()
    for r in records:
        missing = [k for k in REQUIRED if k not in r]
        if missing:
            raise IndexBuildError(f"paragraph {r.get('id')} lacks fields {missing}")
        if r["id"] in seen:
            raise IndexBuildError(f"duplicate paragraph id {r['id']}")
        seen.add(r["id"])
    return records


def content_digest(records: list[dict], model_name: str) -> str:
    """Fingerprint of everything the index depends on: the model and every embedded text."""
    h = hashlib.sha256(model_name.encode())
    for r in sorted(records, key=lambda r: r["id"]):
        h.update(r["id"].encode())
        h.update(embed_key(model_name, r["context_text"]).encode())
        h.update(hashlib.sha256(json.dumps(
            [r["text"], r["part"], r["section"]], ensure_ascii=False).encode()).digest())
    return h.hexdigest()


def _write_parquet(path: Path, records: list[dict]) -> None:
    import pyarrow as pa
    import pyarrow.parquet as pq

    cols = [k for k in records[0] if k != "amounts"]
    data = {k: [r.get(k) for r in records] for k in cols}
    data["amounts_json"] = [json.dumps(r["amounts"], ensure_ascii=False) for r in records]
    pq.write_table(pa.table(data), path)


def _version_json(
    records: list[dict], cfg: Settings, data_dir: Path, name: str, digest: str,
    stats: EmbedStats, model: str, dim: int, now: str,
) -> dict:
    manifest = load_manifest(data_dir, cfg.window.financial_years)
    sha = {s.speech_id: s.active_sha256 for s in manifest.speeches}
    counts: dict[str, int] = {}
    per_speech: dict[str, list[str]] = {}
    for r in records:
        counts[r["speech_id"]] = counts.get(r["speech_id"], 0) + 1
        per_speech.setdefault(r["speech_id"], []).append(r["text_hash"])
    return {
        "version": name, "created_at": now,
        "models": {"embedding": model, "dimension": dim},
        "counts": counts, "total_paragraphs": len(records),
        # the "hash list": identical when no data changed, whatever the build time
        "content_digest": digest,
        "speech_pdf_sha256": {sid: sha.get(sid) for sid in counts},
        "paragraph_hashes": {sid: hashlib.sha256("\n".join(h).encode()).hexdigest()
                             for sid, h in per_speech.items()},
        "embedded_this_build": stats.embedded, "served_from_cache": stats.cached,
    }


def hash_list(meta: dict) -> dict:
    """The part of version.json that must be identical across no-change rebuilds."""
    return {k: meta[k] for k in ("content_digest", "speech_pdf_sha256", "paragraph_hashes",
                                 "counts", "models")}


def build_index(
    data_dir: Path,
    cfg: Settings,
    embedder: Embedder | None = None,
    publish_new: bool = True,
    force: bool = False,
    today: date | None = None,
) -> BuildResult:
    records = read_paragraphs(data_dir)
    model = embedder.model_name if embedder else cfg.models.embedding
    digest = content_digest(records, model)

    current = active_version(data_dir)
    if current and not force:
        try:
            if read_version_json(data_dir, current).get("content_digest") == digest:
                return BuildResult("unchanged", current, True, digest,
                                   read_version_json(data_dir, current)["counts"],
                                   EmbedStats(total=len(records), cached=len(records)))
        except FileNotFoundError:
            pass  # active pointer names a missing version: rebuild below

    embedder = embedder or FastEmbedder(cfg.models.embedding, data_dir / "cache" / "models")
    cache = EmbeddingCache(data_dir / "cache" / "embeddings.parquet", embedder.model_name)
    vectors, stats = embed_records(records, embedder, cache)
    cache.save({embed_key(embedder.model_name, r["context_text"]) for r in records})

    root = indexes_dir(data_dir)
    root.mkdir(parents=True, exist_ok=True)
    name = next_version_name(data_dir, today)
    tmp = root / f".building-{name}"
    if tmp.exists():
        shutil.rmtree(tmp)
    tmp.mkdir()
    try:
        _write_parquet(tmp / "paragraphs.parquet", records)
        n_points = build_qdrant(tmp / "qdrant", records, vectors)
        keyword = KeywordIndex.build(records)
        keyword.save(tmp / "bm25.pkl")

        counts = {}
        for r in records:
            counts[r["speech_id"]] = counts.get(r["speech_id"], 0) + 1
        if not (len(records) == len(vectors) == n_points == sum(keyword.counts().values())):
            raise IndexBuildError(
                f"count mismatch: {len(records)} paragraphs, {len(vectors)} vectors, "
                f"{n_points} stored points, {sum(keyword.counts().values())} BM25 entries")
        if keyword.counts() != counts:
            raise IndexBuildError(f"per-speech BM25 counts {keyword.counts()} != {counts}")

        meta = _version_json(records, cfg, data_dir, name, digest, stats, embedder.model_name,
                             embedder.dim, now_iso())
        (tmp / "version.json").write_text(
            json.dumps(meta, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
            encoding="utf-8", newline="\n")
        tmp.rename(root / name)  # complete: now it exists under its real name
    except Exception:
        shutil.rmtree(tmp, ignore_errors=True)
        raise

    if publish_new:
        publish(data_dir, name)
    pruned = prune(data_dir, cfg.index.keep_versions)
    return BuildResult("built", name, publish_new, digest, counts, stats, pruned)
