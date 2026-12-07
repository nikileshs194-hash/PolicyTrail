"""Memory check for the free Render instance (about 512 MB; budget < 400 MB, see implementation.md).

Loads what the live service will hold - the active index, the embedding model and the re-ranker -
runs one query through each, and reports the process's resident memory after every step.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

BUDGET_MB = 400.0


def rss_mb() -> float:
    import psutil

    return psutil.Process(os.getpid()).memory_info().rss / 1024 / 1024


@dataclass
class MemoryReport:
    steps: list[tuple[str, float]] = field(default_factory=list)

    @property
    def peak_mb(self) -> float:
        return max(mb for _, mb in self.steps)

    @property
    def ok(self) -> bool:
        return self.peak_mb < BUDGET_MB

    def render(self) -> str:
        rows = ["# Memory with index + embedding model + re-ranker loaded", "",
                "| Step | Resident memory (MB) |", "|---|---:|"]
        rows += [f"| {name} | {mb:.0f} |" for name, mb in self.steps]
        rows += ["", (f"Peak **{self.peak_mb:.0f} MB** against a budget of {BUDGET_MB:.0f} MB "
                 f"(Render free instance ~512 MB): **{'within budget' if self.ok else 'OVER BUDGET'}**."),
                 ""]
        return "\n".join(rows)


def measure(data_dir: Path, embedding_model: str, reranker_model: str) -> MemoryReport:
    from fastembed.rerank.cross_encoder import TextCrossEncoder

    from .embed import LOW_MEMORY, RERANK_BATCH, FastEmbedder
    from .loader import load_active_index
    from .vectordb import vector_search

    rep = MemoryReport([("process start", rss_mb())])
    cache = data_dir / "cache" / "models"
    idx = load_active_index(data_dir)
    rep.steps.append(("index loaded (paragraphs + BM25)", rss_mb()))
    emb = FastEmbedder(embedding_model, cache)
    qv = emb.embed_query("tax incentives for startups")
    rep.steps.append(("embedding model loaded + 1 query", rss_mb()))
    sid = idx.speech_ids()[0]
    vector_search(idx.qdrant(), qv, sid, 30)
    idx.keyword.search(sid, "tax incentives for startups", 30)
    rep.steps.append(("Qdrant opened + 1 vector and 1 BM25 search", rss_mb()))
    ce = TextCrossEncoder(model_name=reranker_model, cache_dir=str(cache), **LOW_MEMORY)
    docs = [p["text"] for p in idx.paragraphs[:20]]
    list(ce.rerank("tax incentives for startups", docs, batch_size=RERANK_BATCH))
    rep.steps.append(("re-ranker loaded + 20 documents scored", rss_mb()))
    idx.close()
    return rep
