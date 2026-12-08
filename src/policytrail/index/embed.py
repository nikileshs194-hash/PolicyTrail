"""Dense embeddings with a content-addressed cache.

``context_text`` (label | part | section | para | text) is embedded, so a short paragraph carries
its own setting. Vectors are cached in ``data/cache/embeddings.parquet`` under the SHA-256 of the
text that was embedded plus the model name: an unchanged paragraph is never embedded twice, and a
changed heading or a different model can never return a stale vector.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

import numpy as np

CACHE_FILE = "embeddings.parquet"
MODEL_CACHE_DIR = "models"
BATCH = 64


class Embedder(Protocol):
    model_name: str
    dim: int

    def embed_passages(self, texts: list[str]) -> np.ndarray: ...

    def embed_query(self, text: str) -> np.ndarray: ...


# Keeps ONNX Runtime from reserving a large scratch-memory arena: matters on the free Render
# instance (~512 MB). One thread is plenty for one query at a time.
LOW_MEMORY = {"enable_cpu_mem_arena": False, "threads": 1}
RERANK_BATCH = 4  # memory check: the re-ranker scores in small batches (see online/rerank.py)


class FastEmbedder:
    """Local ONNX embedding model (no PyTorch, no API, no cost)."""

    def __init__(self, model_name: str, cache_dir: Path | None = None):
        from ..lowmem import lazy_models

        self.model_name = model_name
        self._cache_dir = str(cache_dir) if cache_dir else None
        self._lazy = lazy_models()
        self._loaded = None
        self._dim: int | None = None
        if not self._lazy:
            _ = self._model  # load now (normal mode: faster per query)

    @property
    def _model(self):
        if self._loaded is None:
            from fastembed import TextEmbedding

            self._loaded = TextEmbedding(model_name=self.model_name, cache_dir=self._cache_dir,
                                         **LOW_MEMORY)
            if self._dim is None:
                self._dim = len(next(iter(self._loaded.embed(["dimension probe"]))))
        return self._loaded

    @property
    def dim(self) -> int:
        if self._dim is None:
            _ = self._model
        return self._dim  # type: ignore[return-value]

    def release(self) -> None:
        """Free the model (low-memory mode only); it is reloaded on the next use."""
        if self._lazy and self._loaded is not None:
            from ..lowmem import give_memory_back

            self._loaded = None
            give_memory_back()

    def embed_passages(self, texts: list[str]) -> np.ndarray:
        if not texts:
            return np.zeros((0, self.dim), dtype=np.float32)
        return np.asarray(list(self._model.passage_embed(texts, batch_size=BATCH)),
                          dtype=np.float32)

    def embed_query(self, text: str) -> np.ndarray:
        return np.asarray(next(iter(self._model.query_embed([text]))), dtype=np.float32)


def embed_key(model_name: str, context_text: str) -> str:
    return hashlib.sha256(f"{model_name}\n{context_text}".encode()).hexdigest()


@dataclass
class EmbedStats:
    total: int = 0
    embedded: int = 0  # computed by the model this run
    cached: int = 0    # served from the cache


class EmbeddingCache:
    def __init__(self, path: Path, model_name: str):
        self.path = path
        self.model_name = model_name
        self.vectors: dict[str, np.ndarray] = {}
        if path.exists():
            import pyarrow.parquet as pq

            t = pq.read_table(path).to_pydict()
            for key, model, vec in zip(t["key"], t["model"], t["vector"], strict=True):
                if model == model_name:
                    self.vectors[key] = np.asarray(vec, dtype=np.float32)

    def save(self, keep_keys: set[str]) -> None:
        """Write the cache atomically, dropping vectors no paragraph uses any more."""
        import pyarrow as pa
        import pyarrow.parquet as pq

        keys = sorted(k for k in self.vectors if k in keep_keys)
        table = pa.table({
            "key": keys,
            "model": [self.model_name] * len(keys),
            "vector": [self.vectors[k].tolist() for k in keys]})
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".parquet.tmp")
        pq.write_table(table, tmp)
        tmp.replace(self.path)


def embed_records(
    records: list[dict], embedder: Embedder, cache: EmbeddingCache
) -> tuple[np.ndarray, EmbedStats]:
    """One vector per record, in record order. Only cache misses reach the model."""
    keys = [embed_key(embedder.model_name, r["context_text"]) for r in records]
    stats = EmbedStats(total=len(records))
    # embed each distinct missing text once, even if two records share it
    missing: dict[str, str] = {}
    for k, r in zip(keys, records, strict=True):
        if k not in cache.vectors and k not in missing:
            missing[k] = r["context_text"]
    stats.cached = sum(1 for k in keys if k in cache.vectors)
    if missing:
        new = embedder.embed_passages(list(missing.values()))
        if len(new) != len(missing):
            raise RuntimeError(f"embedder returned {len(new)} vectors for {len(missing)} texts")
        for k, v in zip(missing, new, strict=True):
            cache.vectors[k] = v
    stats.embedded = len(missing)
    mat = np.vstack([cache.vectors[k] for k in keys]) if keys else np.zeros(
        (0, embedder.dim), dtype=np.float32)
    if mat.shape[1:] != (embedder.dim,):
        raise RuntimeError(f"cached vector size {mat.shape[1:]} != model dimension {embedder.dim}")
    return mat, stats
