"""Query planner (A12): question -> ``{themes[], mode}``.

Rules handle the common shapes without any LLM ("A", "A vs B", "compare A and B", "A and B together");
when a Groq client is available it plans the rest with structured output. The plan is validated either
way (1-3 themes, short, known mode), so a bad model answer falls back to the rules.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from ..llm.groq_client import GroqClient, LLMUnavailable
from ..llm.prompts import delimit, get_prompt

MODES = {"single", "compare", "intersection"}
MAX_THEMES = 3
MAX_THEME_CHARS = 60
_SPLIT = re.compile(r"\s+(?:vs\.?|versus|and|&|with)\s+|\s*,\s*", re.IGNORECASE)
_COMPARE = re.compile(r"^\s*(?:compare|comparison of|compare between)\s+", re.IGNORECASE)
_TOGETHER = re.compile(r"\b(?:together|both|at the same time|combined)\b", re.IGNORECASE)


@dataclass
class Plan:
    themes: list[str]
    mode: str
    source: str            # "rules" | "llm"


def _tidy(t: str) -> str:
    t = re.sub(r"\b(?:together|both|combined)\b", "", t, flags=re.IGNORECASE)
    return re.sub(r"\s+", " ", t).strip(" .?!:;\"'")


def plan_by_rules(question: str) -> Plan:
    q = question.strip()
    is_compare = bool(_COMPARE.match(q)) or bool(re.search(r"\b(?:vs\.?|versus)\b", q, re.IGNORECASE))
    body = _COMPARE.sub("", q)
    parts = [_tidy(p) for p in _SPLIT.split(body)] if (is_compare or _TOGETHER.search(q)) else [_tidy(q)]
    parts = [p for p in dict.fromkeys(parts) if p][:MAX_THEMES]
    if len(parts) < 2:
        return Plan([_tidy(q)], "single", "rules")
    return Plan(parts, "compare" if is_compare else "intersection", "rules")


def _valid(data: dict) -> Plan | None:
    themes, mode = data.get("themes"), data.get("mode")
    if mode not in MODES or not isinstance(themes, list):
        return None
    clean = [re.sub(r"\s+", " ", t).strip() for t in themes if isinstance(t, str)]
    clean = [t for t in dict.fromkeys(clean) if t and len(t) <= MAX_THEME_CHARS][:MAX_THEMES]
    if not clean or (mode != "single" and len(clean) < 2):
        return None
    return Plan(clean[:1] if mode == "single" else clean, mode, "llm")


def make_plan(question: str, client: GroqClient | None = None) -> Plan:
    rules = plan_by_rules(question)
    # a short plain topic needs no model; only ask when the question is a full sentence
    if client is None or len(question.split()) <= 4:
        return rules
    prompt = get_prompt("plan")
    try:
        data = client.chat_json(prompt.text, delimit("question", question), salt=prompt.version)
    except LLMUnavailable:
        return rules
    return _valid(data) or rules
