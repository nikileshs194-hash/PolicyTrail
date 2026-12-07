"""Borderline relevance check: one LLM yes/no per borderline paragraph (small model, cached).

Only paragraphs whose re-ranker score lies in the borderline band are ever sent. The judge answers
a narrow question - is the paragraph substantively about the theme - and cannot add or change any
text; failure or doubt means "no", which keeps the gate conservative.
"""

from __future__ import annotations

from typing import Protocol

from ..llm.groq_client import GroqClient, LLMUnavailable


class Judge(Protocol):
    def relevant(self, theme: str, paragraph_text: str) -> bool | None: ...


_SYSTEM = (
    "You judge whether a paragraph of an Indian Union Budget speech is substantively about a "
    "theme. A passing or generic mention does not count; a specific proposal, scheme, allocation "
    "or policy statement on the theme does. Answer with JSON: {\"relevant\": true} or "
    "{\"relevant\": false}."
)


class LLMJudge:
    def __init__(self, client: GroqClient):
        self.client = client
        self.calls = 0

    def relevant(self, theme: str, paragraph_text: str) -> bool | None:
        self.calls += 1
        try:
            data = self.client.chat_json(
                _SYSTEM, f"Theme: {theme}\n\nParagraph:\n{paragraph_text}")
        except LLMUnavailable:
            return None
        value = data.get("relevant")
        return value if isinstance(value, bool) else None
