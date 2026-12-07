"""Wires the three guardrail layers and the audit log together (called once at start-up)."""

from __future__ import annotations

import logging
from pathlib import Path

from ..llm.groq_client import GroqClient
from ..settings import Settings
from .auditlog import AuditLog
from .expand import load_themes
from .guard import Guard
from .verify import Verifier

log = logging.getLogger("policytrail")


def build_guardrails(cfg: Settings, data_dir: Path, check_client: GroqClient | None,
                     index_version: str) -> tuple[Guard, Verifier, AuditLog]:
    if cfg.models.llm_check and cfg.models.llm_check == cfg.models.llm_generate:
        log.warning("llm_check and llm_generate are the same model: the claim check is not independent "
                    "(set POLICYTRAIL_LLM_CHECK to a different model family)")
    audit = AuditLog(data_dir / "audit.jsonl", index_version)
    return Guard(load_themes(), check_client, audit), Verifier(check_client, audit), audit
