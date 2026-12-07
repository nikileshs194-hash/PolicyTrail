"""One generation call per speech (never one long prompt), then deterministic post-checks.

Input is only that speech's gated paragraphs. Output per item: ``{para_no, quote, statement}``.
An item survives only if
  * its ``para_no`` is one of the paragraphs that were sent,
  * its ``quote`` is an exact substring of that paragraph (whitespace-normalised),
  * every number in its ``statement`` also appears in the paragraph (amounts copied exactly).
Anything else is dropped and reported, so a model slip can never become a citation.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from ..llm.groq_client import GroqClient, LLMUnavailable
from ..llm.prompts import delimit, get_prompt
from .extractive import best_sentence
from .search import ScoredParagraph

MAX_STATEMENT_CHARS = 400
_NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")


@dataclass
class Item:
    para_no: int
    paragraph_id: str
    quote: str
    statement: str
    source: str                  # "llm" | "extractive"


@dataclass
class Dropped:
    para_no: int | None
    text: str
    reason: str


@dataclass
class SpeechGeneration:
    items: list[Item] = field(default_factory=list)
    dropped: list[Dropped] = field(default_factory=list)
    mode: str = "llm"            # "llm" | "extractive" | "extractive (fallback)"
    calls: int = 0


def squash(text: str) -> str:
    return " ".join(text.split())


def numbers(text: str) -> set[str]:
    return {n.rstrip(",").replace(",", "") for n in _NUMBER.findall(text)}


def check_item(raw: dict, by_no: dict[int, ScoredParagraph]) -> tuple[Item | None, Dropped | None]:
    """Deterministic post-check of one model item."""
    para_no = raw.get("para_no")
    quote, statement = raw.get("quote"), raw.get("statement")
    if not isinstance(para_no, int) or para_no not in by_no:
        return None, Dropped(para_no if isinstance(para_no, int) else None, str(statement or ""),
                             "cited paragraph is not in the retrieved set")
    if not isinstance(quote, str) or not isinstance(statement, str) or not quote.strip() \
            or not statement.strip():
        return None, Dropped(para_no, str(statement or ""), "missing quote or statement")
    p = by_no[para_no]
    quote = squash(quote)
    if quote not in squash(p.text):
        return None, Dropped(para_no, statement, "quote is not an exact substring of the paragraph")
    if len(statement) > MAX_STATEMENT_CHARS:
        return None, Dropped(para_no, statement, "statement too long")
    if not numbers(statement) <= numbers(p.text):
        return None, Dropped(para_no, statement, "statement contains a number not in the paragraph")
    return Item(para_no, p.id, quote, squash(statement), "llm"), None


def extractive_items(paragraphs: list[ScoredParagraph], terms: list[str], theme: str) -> list[Item]:
    out = []
    for p in paragraphs:
        q = best_sentence(p.text, terms, theme)
        out.append(Item(p.para_no, p.id, q, f"“{q}”", "extractive"))   # inside marked quotes
    return out


def generate_speech(client: GroqClient | None, theme: str, paragraphs: list[ScoredParagraph],
                    terms: list[str], extractive: bool = False) -> SpeechGeneration:
    if not paragraphs:
        return SpeechGeneration(mode="llm" if client and not extractive else "extractive")
    if extractive or client is None:
        return SpeechGeneration(extractive_items(paragraphs, terms, theme),
                                mode="extractive" if extractive else "extractive (fallback)")
    prompt = get_prompt("generate")
    user = delimit("theme", theme) + "\n" + "\n".join(
        f'<paragraph para_no="{p.para_no}">{p.text.replace("<", "(").replace(">", ")")}</paragraph>'
        for p in paragraphs)
    try:
        data = client.chat_json(prompt.text, user, salt=prompt.version)
    except LLMUnavailable:
        return SpeechGeneration(extractive_items(paragraphs, terms, theme),
                                mode="extractive (fallback)")
    gen = SpeechGeneration(calls=1)
    by_no = {p.para_no: p for p in paragraphs}
    raw_items = data.get("items")
    if not isinstance(raw_items, list):
        gen.dropped.append(Dropped(None, "", "model output has no items list"))
        raw_items = []
    seen: set[tuple[int, str]] = set()
    for raw in raw_items:
        if not isinstance(raw, dict):
            gen.dropped.append(Dropped(None, str(raw)[:80], "item is not an object"))
            continue
        item, drop = check_item(raw, by_no)
        if drop:
            gen.dropped.append(drop)
        elif (item.para_no, item.statement) not in seen:
            seen.add((item.para_no, item.statement))
            gen.items.append(item)
        else:
            gen.dropped.append(Dropped(item.para_no, item.statement, "duplicate statement"))
    if paragraphs and not gen.items:
        # the model gave nothing usable: fall back so the user still sees the evidence
        gen.items = extractive_items(paragraphs[:3], terms, theme)
        gen.mode = "extractive (fallback)"
    return gen
