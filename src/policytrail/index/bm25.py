"""Keyword index: one BM25 per speech, so per-speech search needs no filtering.

Tokenisation keeps scheme abbreviations ("PMKVY", "ITI", "5G") as single lower-case tokens and
splits hyphenated names ("PM-KISAN" -> "pm", "kisan") the same way for documents and queries.
The pickle is produced and read by this project only; never load a pickle from elsewhere.
"""

from __future__ import annotations

import pickle
import re
from pathlib import Path

from rank_bm25 import BM25Okapi

_TOKEN = re.compile(r"[a-z0-9]+")
STOPWORDS = frozenset(
    ["a", "an", "and", "are", "as", "at", "be", "been", "by", "for", "from", "has", "have", "in", "is", "it", "its", "of", "on", "or", "that", "the", "this", "to", "was", "were", "will", "with", "which", "who", "also"])


def tokenize(text: str) -> list[str]:
    return [t for t in _TOKEN.findall(text.lower()) if t not in STOPWORDS]


def doc_text(record: dict) -> str:
    """What is indexed: the section heading (a strong topical cue) plus the paragraph text."""
    return f"{record.get('section') or ''} {record['text']}"


class SpeechBM25:
    def __init__(self, ids: list[str], tokens: list[list[str]]):
        self.ids = ids
        self.model = BM25Okapi(tokens) if tokens else None

    def __len__(self) -> int:
        return len(self.ids)


class KeywordIndex:
    def __init__(self, per_speech: dict[str, SpeechBM25]):
        self.per_speech = per_speech

    @classmethod
    def build(cls, records: list[dict]) -> KeywordIndex:
        by: dict[str, list[dict]] = {}
        for r in records:
            by.setdefault(r["speech_id"], []).append(r)
        return cls({
            sid: SpeechBM25([r["id"] for r in rows], [tokenize(doc_text(r)) for r in rows])
            for sid, rows in by.items()})

    def counts(self) -> dict[str, int]:
        return {sid: len(b) for sid, b in self.per_speech.items()}

    def search(self, speech_id: str, query: str, top_k: int = 30) -> list[tuple[str, float]]:
        """Best paragraph ids of one speech, highest score first. Zero-score hits are dropped."""
        bm = self.per_speech.get(speech_id)
        q = tokenize(query)
        if bm is None or bm.model is None or not q:
            return []
        scores = bm.model.get_scores(q)
        order = sorted(range(len(scores)), key=lambda i: (-scores[i], i))[:top_k]
        return [(bm.ids[i], float(scores[i])) for i in order if scores[i] > 0]

    def save(self, path: Path) -> None:
        with open(path, "wb") as f:
            pickle.dump(self.per_speech, f, protocol=pickle.HIGHEST_PROTOCOL)

    @classmethod
    def load(cls, path: Path) -> KeywordIndex:
        with open(path, "rb") as f:
            return cls(pickle.load(f))
