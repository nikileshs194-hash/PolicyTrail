"""Cross-encoder re-ranking: reads the theme and a paragraph *together* and scores how well the
paragraph is about the theme. Local ONNX model (fastembed), no API, no cost.

Scores are raw model logits: higher is more relevant, and the relevance gate compares them with a
threshold calibrated on the gold set. They are only comparable within one model.

Two memory profiles (the scores are identical, only speed and memory differ):
* serving (default): no scratch-memory arena, small batches - fits the free 512 MB instance;
* ``fast=True``: arena on, larger batches - about 2x faster, +80 MB, for offline evaluation.
"""

from __future__ import annotations

from typing import Protocol

RERANK_BATCH = 4
FAST_BATCH = 16


class Reranker(Protocol):
    model_name: str

    def score(self, query: str, documents: list[str]) -> list[float]: ...


class CrossEncoderReranker:
    def __init__(self, model_name: str, cache_dir=None, threads: int = 4, fast: bool = False):
        from ..lowmem import lazy_models

        self.model_name = model_name
        self._batch = FAST_BATCH if fast else RERANK_BATCH
        self._args = {"model_name": model_name, "cache_dir": str(cache_dir) if cache_dir else None,
                      "threads": threads, "enable_cpu_mem_arena": fast}
        self._lazy = lazy_models()
        self._loaded = None
        if not self._lazy:
            _ = self._model

    @property
    def _model(self):
        if self._loaded is None:
            from fastembed.rerank.cross_encoder import TextCrossEncoder

            self._loaded = TextCrossEncoder(**self._args)
        return self._loaded

    def release(self) -> None:
        """Free the model (low-memory mode only); it is reloaded on the next use."""
        if self._lazy and self._loaded is not None:
            from ..lowmem import give_memory_back

            self._loaded = None
            give_memory_back()

    def score(self, query: str, documents: list[str]) -> list[float]:
        if not documents:
            return []
        return [float(s) for s in self._model.rerank(query, documents, batch_size=self._batch)]


class QuickScorer:
    """Stand-in for the cross-encoder on very weak hosts (Render free tier: 0.1 CPU, where the real
    re-ranker needs minutes per search). It scores a candidate by its search rank only; the gate then
    adds the literal-term bonus, so a speech counts as a mention only when a retrieved paragraph
    literally names a theme term. Conservative, instant, and labelled as quick mode in the answer."""

    model_name = "quick-rank-only"

    def score(self, query: str, documents: list[str]) -> list[float]:
        return [max(2.0 - 0.5 * i, -2.9) for i in range(len(documents))]

    def release(self) -> None:
        return


def quick_mode() -> bool:
    """On by default when the host sets PORT (Render); POLICYTRAIL_QUICK_MODE=0/1 overrides."""
    import os

    return os.environ.get("POLICYTRAIL_QUICK_MODE", "1" if "PORT" in os.environ else "") == "1"


def rerank_text(record: dict) -> str:
    """What the cross-encoder reads for a paragraph: its section heading and its text."""
    section = record.get("section")
    return f"{section}. {record['text']}" if section else record["text"]
