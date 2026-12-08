"""Per-speech hybrid candidate retrieval: BM25 + vector search merged with Reciprocal Rank Fusion.

Each speech is searched on its own (own BM25, Qdrant filter on ``speech_id``), because the product
must answer for *every* speech - a global top-k would let one speech crowd out the others.
"""

from __future__ import annotations

import os
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

import numpy as np

from ..index.embed import Embedder
from ..index.loader import IndexHandle
from ..index.vectordb import vector_search
from .expand import ExpandedTheme

EXPANSION_TERMS_IN_QUERY = 10


def rrf(rankings: Iterable[list[str]], k: int = 60) -> dict[str, float]:
    """Reciprocal Rank Fusion: score(d) = sum over lists of 1 / (k + rank), rank starting at 1."""
    scores: dict[str, float] = {}
    for ranking in rankings:
        for rank, pid in enumerate(ranking, start=1):
            scores[pid] = scores.get(pid, 0.0) + 1.0 / (k + rank)
    return scores


@dataclass
class QueryVectors:
    theme: np.ndarray
    expanded: np.ndarray
    bm25_text: str


def query_vectors(embedder: Embedder, ex: ExpandedTheme) -> QueryVectors:
    """Embed the theme alone and the theme with its leading expansion terms (done once per theme)."""
    extra = [t for t in ex.terms if t.lower() != ex.theme.lower()][:EXPANSION_TERMS_IN_QUERY]
    expanded_text = f"{ex.canonical}: {', '.join(extra)}" if extra else ex.canonical
    return QueryVectors(embedder.embed_query(ex.canonical), embedder.embed_query(expanded_text),
                        " ".join(ex.terms))


@dataclass
class Candidate:
    id: str
    rrf: float
    ranks: dict[str, int] = field(default_factory=dict)  # list name -> 1-based rank


def candidates_for_speech(
    handle: IndexHandle, speech_id: str, qv: QueryVectors, bm25_k: int = 30, vector_k: int = 30,
    rrf_k: int = 60, top_n: int = 20, use_bm25: bool = True, use_expansion: bool = True,
) -> list[Candidate]:
    """Fused top ``top_n`` paragraph ids of one speech."""
    lists: dict[str, list[str]] = {}
    lists["vec"] = [i for i, _ in vector_search(handle.qdrant(), qv.theme, speech_id, vector_k)]
    if use_expansion:
        lists["vec_expanded"] = [
            i for i, _ in vector_search(handle.qdrant(), qv.expanded, speech_id, vector_k)]
    if use_bm25:
        lists["bm25"] = [i for i, _ in handle.keyword.search(speech_id, qv.bm25_text, bm25_k)]
    fused = rrf(lists.values(), rrf_k)
    out = []
    for pid, score in sorted(fused.items(), key=lambda kv: (-kv[1], kv[0]))[:top_n]:
        out.append(Candidate(pid, score, {n: lst.index(pid) + 1 for n, lst in lists.items()
                                          if pid in lst}))
    return out


def candidates_all_speeches(
    handle: IndexHandle, qv: QueryVectors, workers: int | None = None, **kw
) -> dict[str, list[Candidate]]:
    """Retrieve for every speech in the index, in parallel."""
    ids = handle.speech_ids()
    workers = workers or int(os.environ.get("POLICYTRAIL_WORKERS", "1" if "PORT" in os.environ else "6"))  # Render free tier sets 1
    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = list(pool.map(lambda s: candidates_for_speech(handle, s, qv, **kw), ids))
    return dict(zip(ids, results, strict=True))
