"""Absence audit (feature A16): proof that a "No mention" missed nothing literal.

Before a speech is reported as "No mention", every paragraph of that speech is swept for the
expanded terms: whole-word, case-insensitive, alias-aware; fuzzy matching (<= 1 edit) only for
terms of at least ``fuzzy_min_length`` characters so short abbreviations such as "AI" can never
match by accident. Paragraphs that contain a term are force-scored by the re-ranker. Those that
still fail are shown in the "Why?" panel as "term present, not about the theme".
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache


@dataclass(frozen=True)
class TermHit:
    paragraph_id: str
    term: str       # the dictionary term that matched
    matched: str    # the text actually found (differs from ``term`` for a fuzzy hit)
    fuzzy: bool


@lru_cache(maxsize=2048)
def _term_regex(term: str) -> re.Pattern:
    words = [re.escape(w) for w in term.split()]
    # hyphen and space are interchangeable ("start-up" / "start up"); letters/digits bound the match
    body = r"[\s\-]+".join(words)
    return re.compile(rf"(?<![A-Za-z0-9]){body}(?![A-Za-z0-9])", re.IGNORECASE)


def whole_word_hits(text: str, terms: list[str]) -> list[tuple[str, str]]:
    """(term, matched text) for every term found as a whole word / phrase in ``text``."""
    out = []
    for term in terms:
        m = _term_regex(term.replace("-", " ")).search(text)
        if m:
            out.append((term, m.group(0)))
    return out


def fuzzy_hits(text: str, terms: list[str], min_length: int, max_edits: int) -> list[tuple[str, str]]:
    """Terms of ``>= min_length`` characters found within ``max_edits`` edits, as whole tokens."""
    from rapidfuzz.distance import Levenshtein

    out = []
    tokens = re.findall(r"[A-Za-z0-9]+", text)
    for term in terms:
        if len(term) < min_length or " " in term.strip():
            continue  # phrases are matched exactly; short terms never fuzzily
        t = term.lower()
        for tok in tokens:
            if len(tok) >= min_length and tok.lower() != t and \
                    Levenshtein.distance(tok.lower(), t, score_cutoff=max_edits) <= max_edits:
                out.append((term, tok))
                break
    return out


def sweep_speech(
    paragraphs: list[dict], terms: list[str], fuzzy_min_length: int = 6, fuzzy_max_edits: int = 1,
    fuzzy: bool = True,
) -> list[TermHit]:
    """Every term hit in one speech, exact first. A paragraph can appear several times."""
    hits: list[TermHit] = []
    for p in paragraphs:
        text = f"{p.get('section') or ''} {p['text']}"
        exact = whole_word_hits(text, terms)
        hits += [TermHit(p["id"], t, m, False) for t, m in exact]
        if fuzzy:
            found = {t for t, _ in exact}
            hits += [TermHit(p["id"], t, m, True)
                     for t, m in fuzzy_hits(text, [x for x in terms if x not in found],
                                            fuzzy_min_length, fuzzy_max_edits)]
    return hits
