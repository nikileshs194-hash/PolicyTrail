"""Scheme extraction and the cross-year scheme graph (A9, A10 support).

Deterministic by default (no LLM, free and reproducible): a scheme is a capitalised name ending in or
containing a scheme word ("Yojana", "Mission", "Scheme", "Fund", ...) or an alias listed in
``config/scheme_aliases.yaml``. Aliases are merged to one canonical name. The graph links each
scheme to the speeches and paragraphs that mention it, which gives the tags "First mentioned in
this speech" and "Also mentioned in ...".
"""

from __future__ import annotations

import json
import re
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from ..settings import ROOT

ALIASES_FILE = ROOT / "config" / "scheme_aliases.yaml"
SCHEME_WORDS = (
    "Yojana", "Mission", "Scheme", "Abhiyan", "Fund", "Programme", "Program", "Initiative", "Corridor",
    "Nidhi", "Kosh", "Bima", "Mudra", "Udaan", "Shakti", "Mandate", "Policy", "Campaign", "Council",
)
_CAP = r"(?:[A-Z][\w\-’']*|of|for|and|on|in|the|to)"
_NAME = re.compile(
    rf"\b((?:[A-Z][\w\-’']*\s+){{0,5}}(?:{'|'.join(SCHEME_WORDS)})(?:\s+(?:of|for|on|in)\s+[A-Z][\w\-’']*"
    rf"(?:\s+[A-Z][\w\-’']*){{0,2}})?)\b")
_STOP_LEAD = {"The", "This", "These", "That", "Our", "In", "For", "With", "Under", "A", "An", "Its", "Their",
              "And", "Of", "To", "On", "By", "At", "Also", "National", "Central", "State"}
_KEEP_LEAD = {"National"}   # "National Mission on ..." is a name; bare "National Fund" still passes


def load_aliases(path: Path = ALIASES_FILE) -> dict[str, str]:
    """lower-cased alias -> canonical name (the canonical name maps to itself)."""
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))["schemes"]
    out: dict[str, str] = {}
    for canon, aliases in raw.items():
        out[canon.lower()] = canon
        for a in aliases:
            out[a.lower()] = canon
    return out


def _clean(name: str) -> str:
    words = name.split()
    while words and words[0] in _STOP_LEAD - _KEEP_LEAD:
        words.pop(0)
    return " ".join(words)


def extract_schemes(text: str, aliases: dict[str, str] | None = None) -> list[str]:
    """Canonical scheme names found in one paragraph (order of first appearance, no duplicates)."""
    aliases = load_aliases() if aliases is None else aliases
    found: dict[str, int] = {}
    lowered = text.lower()
    for alias, canon in aliases.items():
        m = re.search(rf"(?<![\w]){re.escape(alias)}(?![\w])", lowered)
        if m:
            found.setdefault(canon, m.start())
    for m in _NAME.finditer(text):
        name = _clean(m.group(1))
        if len(name.split()) < 2:
            continue
        canon = aliases.get(name.lower(), name)
        found.setdefault(canon, m.start())
    return [n for n, _ in sorted(found.items(), key=lambda kv: kv[1])]


@dataclass
class SchemeGraph:
    # canonical scheme -> {speech_id: [para_no, ...]}
    mentions: dict[str, dict[str, list[int]]] = field(default_factory=lambda: defaultdict(dict))
    order: dict[str, int] = field(default_factory=dict)     # speech_id -> chronological order

    def schemes_in(self, speech_id: str, para_no: int) -> list[str]:
        return sorted(s for s, by in self.mentions.items() if para_no in by.get(speech_id, []))

    def tags(self, scheme: str, speech_id: str) -> dict:
        speeches = sorted(self.mentions.get(scheme, {}), key=lambda s: self.order.get(s, 0))
        first = speeches[0] if speeches else None
        return {"scheme": scheme, "first_in": first, "first_here": first == speech_id,
                "also_in": [s for s in speeches if s != speech_id]}

    def to_json(self) -> dict:
        return {"order": self.order, "mentions": self.mentions}

    @classmethod
    def from_json(cls, data: dict) -> SchemeGraph:
        g = cls(order=data["order"])
        g.mentions.update(data["mentions"])
        return g


def build_graph(paragraphs: list[dict], aliases: dict[str, str] | None = None) -> SchemeGraph:
    aliases = load_aliases() if aliases is None else aliases
    g = SchemeGraph()
    for p in paragraphs:
        g.order[p["speech_id"]] = p["order"]
        for s in extract_schemes(f"{p.get('section') or ''}. {p['text']}", aliases):
            g.mentions[s].setdefault(p["speech_id"], []).append(p["para_no"])
    return g


def save_graph(g: SchemeGraph, path: Path) -> None:
    path.write_text(json.dumps(g.to_json(), ensure_ascii=False, indent=1), encoding="utf-8")


def load_graph(path: Path) -> SchemeGraph:
    return SchemeGraph.from_json(json.loads(path.read_text(encoding="utf-8")))
