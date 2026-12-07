"""Settings loader: YAML file + environment variables, validated with pydantic."""

from __future__ import annotations

import os
import re
from pathlib import Path

import yaml
from dotenv import load_dotenv
from pydantic import BaseModel

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG = ROOT / "config" / "policytrail.yaml"
DATA_DIR = ROOT / "data"

_ENV_REF = re.compile(r"\$\{([A-Z0-9_]+)\}")


class SyncSettings(BaseModel):
    schedule: str
    timezone: str
    catch_up_if_older_than_days: int
    base_url: str
    discovery_pages: list[str]
    year_folder_pattern: str
    request_delay_seconds: float
    max_retries: int
    user_agent: str


class WindowSettings(BaseModel):
    financial_years: int


class IngestionSettings(BaseModel):
    min_pages: int
    min_text_chars: int
    max_para_gap_warning: int
    expected_tolerance: int = 2
    expected_paragraphs: dict[str, int] = {}
    min_bytes: int = 100_000
    max_bytes: int = 20_000_000


class RetrievalSettings(BaseModel):
    bm25_top_k: int
    vector_top_k: int
    rrf_k: int
    rerank_top_n: int
    max_paragraphs_per_speech: int
    lexical_bonus: float = 6.0     # added to the re-ranker logit when a paragraph holds a literal term
    lexical_count_weight: float = 4.0   # speech score = best + weight * log(1 + paragraphs naming a term)
    paragraph_floor: float = -3.0       # a mention returns paragraphs scoring at or above this
    rerank_threads: int = 4
    relevance_threshold: float | None = None
    borderline_band: list[float] | None = None


class AbsenceAuditSettings(BaseModel):
    enabled: bool
    fuzzy_min_term_length: int
    fuzzy_max_edits: int


class ModelSettings(BaseModel):
    embedding: str
    reranker: str
    llm_generate: str = ""
    llm_check: str = ""
    temperature: float = 0


class QualityGateSettings(BaseModel):
    max_metric_drop_points: float
    spot_check_paragraphs: int


class IndexSettings(BaseModel):
    keep_versions: int


class RateLimitSettings(BaseModel):
    timeline_requests_per_minute: int


class Settings(BaseModel):
    sync: SyncSettings
    window: WindowSettings
    ingestion: IngestionSettings
    retrieval: RetrievalSettings
    absence_audit: AbsenceAuditSettings
    models: ModelSettings
    quality_gate: QualityGateSettings
    index: IndexSettings
    rate_limit: RateLimitSettings
    groq_api_key: str = ""


def _expand_env(value):
    """Replace ${NAME} with the environment variable (empty string if unset)."""
    if isinstance(value, str):
        return _ENV_REF.sub(lambda m: os.environ.get(m.group(1), ""), value)
    if isinstance(value, dict):
        return {k: _expand_env(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_expand_env(v) for v in value]
    return value


def load_settings(path: Path | str | None = None) -> Settings:
    """Load config YAML, expand ${ENV} references, read secrets from the environment."""
    load_dotenv(ROOT / ".env")
    cfg_path = Path(path) if path else DEFAULT_CONFIG
    with open(cfg_path, encoding="utf-8") as f:
        raw = yaml.safe_load(f)
    data = _expand_env(raw)
    data["groq_api_key"] = os.environ.get("GROQ_API_KEY", "")
    return Settings(**data)
