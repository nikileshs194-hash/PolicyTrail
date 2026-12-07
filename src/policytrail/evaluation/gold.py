"""Gold set: which (theme, speech) pairs really mention the theme, and in which paragraphs."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import yaml


@dataclass(frozen=True)
class GoldPair:
    theme: str
    speech_id: str
    mentioned: bool
    paras: tuple[int, ...]


@dataclass(frozen=True)
class GoldSet:
    pairs: list[GoldPair]

    @property
    def themes(self) -> list[str]:
        return list(dict.fromkeys(p.theme for p in self.pairs))

    @property
    def speeches(self) -> list[str]:
        return list(dict.fromkeys(p.speech_id for p in self.pairs))

    def label(self, theme: str, speech_id: str) -> GoldPair:
        for p in self.pairs:
            if p.theme == theme and p.speech_id == speech_id:
                return p
        raise KeyError((theme, speech_id))


def load_gold(path: Path) -> GoldSet:
    doc = yaml.safe_load(path.read_text(encoding="utf-8"))
    pairs = []
    for t in doc["themes"]:
        for sid, v in t["labels"].items():
            paras = tuple(int(x) for x in v.get("paras") or ())
            mentioned = bool(v["mentioned"])
            if mentioned != bool(paras):
                raise ValueError(f"{t['theme']} / {sid}: mentioned={mentioned} but paras={list(paras)}")
            pairs.append(GoldPair(t["theme"], sid, mentioned, paras))
    return GoldSet(pairs)


def load_second_labeler(path: Path) -> dict[tuple[str, str], bool]:
    """Only the pairs the second labeler filled in (``mentioned`` true/false)."""
    doc = yaml.safe_load(path.read_text(encoding="utf-8"))
    return {(p["theme"], p["speech"]): bool(p["mentioned"])
            for p in doc["pairs"] if p.get("mentioned") is not None}
