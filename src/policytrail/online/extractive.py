"""Quotes-only mode (A19): the gated paragraphs with their best-matching sentence as the quote.

Makes zero LLM calls and is the automatic fallback when Groq is unavailable. Every quote is, by
construction, an exact substring of its paragraph.
"""

from __future__ import annotations

import re

from .audit import _term_regex

_SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9₹(“\"'])")
_WORD = re.compile(r"[a-z0-9]+")


def sentences(text: str) -> list[str]:
    parts = [s.strip() for s in _SENTENCE.split(" ".join(text.split()))]
    return [s for s in parts if s]


def best_sentence(text: str, terms: list[str], theme: str) -> str:
    """Sentence with the most theme-term hits (ties: word overlap with the theme, then earliest)."""
    sents = sentences(text)
    if not sents:
        return " ".join(text.split())
    theme_words = set(_WORD.findall(theme.lower()))
    regexes = [_term_regex(t.replace("-", " ")) for t in terms]

    def score(i_s: tuple[int, str]) -> tuple[int, int, int]:
        i, s = i_s
        norm = s.replace("-", " ")
        hits = sum(1 for r in regexes if r.search(norm))
        overlap = len(theme_words & set(_WORD.findall(s.lower())))
        return (-hits, -overlap, i)

    return min(enumerate(sents), key=score)[1]
