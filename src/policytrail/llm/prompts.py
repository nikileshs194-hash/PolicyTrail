"""Prompt registry: every prompt is a file in ``config/prompts``; its version is a SHA-256 prefix.

The version is part of the LLM cache key, so editing a prompt can never serve answers produced by the
old wording, and every answer receipt records exactly which prompt versions were used.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from functools import cache

from ..settings import ROOT

PROMPT_DIR = ROOT / "config" / "prompts"


@dataclass(frozen=True)
class Prompt:
    name: str
    text: str
    version: str


@cache
def get_prompt(name: str) -> Prompt:
    text = (PROMPT_DIR / f"{name}.txt").read_text(encoding="utf-8").strip()
    return Prompt(name, text, hashlib.sha256(text.encode("utf-8")).hexdigest()[:10])


def prompt_versions() -> dict[str, str]:
    return {p.stem: get_prompt(p.stem).version for p in sorted(PROMPT_DIR.glob("*.txt"))}


def delimit(tag: str, text: str) -> str:
    """Wrap untrusted text as data. Any delimiter-looking text inside it is neutralised."""
    safe = text.replace("<", "(").replace(">", ")")
    return f"<{tag}>{safe}</{tag}>"
