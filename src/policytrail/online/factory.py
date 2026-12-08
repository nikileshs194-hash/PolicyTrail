"""Builds the retrieval engine from config: index + embedder + re-ranker (+ gate + optional judge)."""

from __future__ import annotations

from pathlib import Path

from ..index.embed import FastEmbedder
from ..index.loader import load_active_index
from ..llm.groq_client import make_client
from ..settings import Settings
from .gate import Gate, gate_from_settings
from .judge import LLMJudge
from .rerank import CrossEncoderReranker, QuickScorer, quick_mode
from .search import RetrievalEngine


def make_engine(data_dir: Path, cfg: Settings, *, calibrated: bool = True, fast: bool = False,
                use_llm: bool = True, gate: Gate | None = None) -> RetrievalEngine:
    """``calibrated=False`` skips the gate (used by the calibration run itself)."""
    handle = load_active_index(data_dir)
    models = data_dir / "cache" / "models"
    embedder = FastEmbedder(cfg.models.embedding, models)
    if quick_mode():
        reranker = QuickScorer()
    else:
        reranker = CrossEncoderReranker(cfg.models.reranker, models,
                                        threads=cfg.retrieval.rerank_threads, fast=fast)
    if gate is None and calibrated:
        gate = gate_from_settings(cfg.retrieval)
    client = make_client(cfg, data_dir, "check") if use_llm else None
    return RetrievalEngine(handle, embedder, reranker, cfg, gate, LLMJudge(client) if client else None)


def build_service(data_dir: Path, cfg: Settings, *, use_llm: bool = True, guarded: bool = True):
    """Engine + Groq clients + guardrails -> a ready ``TimelineService``."""
    from .service import TimelineService

    engine = make_engine(data_dir, cfg, use_llm=use_llm)
    gen = make_client(cfg, data_dir, "generate") if use_llm else None
    chk = make_client(cfg, data_dir, "check") if use_llm else None
    guard = verifier = audit = None
    if guarded:
        from .guardrails import build_guardrails

        guard, verifier, audit = build_guardrails(cfg, data_dir, chk, engine.handle.version)
    return TimelineService(engine, cfg, gen, chk, guard=guard, verifier=verifier, audit=audit)


def expansion_client(cfg: Settings, data_dir: Path):
    """Groq client for theme expansion (None when no key or model is configured)."""
    return make_client(cfg, data_dir, "check")
