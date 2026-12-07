"""Answer receipt (A18): everything needed to reproduce or audit an answer."""

from __future__ import annotations

import subprocess
from datetime import UTC, datetime
from functools import lru_cache

from ..llm.prompts import prompt_versions
from ..settings import ROOT, Settings


@lru_cache(maxsize=1)
def code_commit() -> str:
    try:
        out = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True,
                             text=True, timeout=3, check=False)
        return out.stdout.strip() or "unknown"
    except (OSError, subprocess.SubprocessError):
        return "unknown"


def make_receipt(cfg: Settings, index_meta: dict, mode: str, gate_threshold: float,
                 band_lo: float) -> dict:
    return {
        "index_version": index_meta.get("version"),
        "speech_pdf_sha256": index_meta.get("speech_pdf_sha256", {}),
        "models": {"embedding": cfg.models.embedding, "reranker": cfg.models.reranker,
                   "generator": cfg.models.llm_generate or None, "checker": cfg.models.llm_check or None},
        "prompt_versions": prompt_versions(),
        "answer_mode": mode,
        "thresholds": {"relevance": round(gate_threshold, 3), "borderline_low": round(band_lo, 3),
                       "lexical_bonus": cfg.retrieval.lexical_bonus,
                       "paragraph_floor": cfg.retrieval.paragraph_floor},
        "code_commit": code_commit(),
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
    }
