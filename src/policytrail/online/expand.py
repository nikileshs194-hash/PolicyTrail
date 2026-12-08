"""Theme expansion (feature A1): turn what the user typed into the words the speeches may use.

Sources, merged in this order and de-duplicated:
1. the theme as typed;
2. the curated dictionary ``config/themes.yaml`` (synonyms, scheme names, abbreviations);
3. optionally Groq (JSON output, at most 12 extra terms, cached per theme) - skipped when no key
   is configured or the call fails, so retrieval never depends on the network.

The expansion only adds *search terms*. It never decides whether a speech mentions the theme.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from ..llm.groq_client import GroqClient, LLMUnavailable
from ..settings import ROOT

THEMES_FILE = ROOT / "config" / "themes.yaml"
MAX_LLM_TERMS = 12
MAX_TERM_WORDS = 5

_SYSTEM = (
    "You help search Indian Union Budget speeches. Given a theme, list words and short phrases "
    "that a budget speech could use when talking about it: synonyms, scheme or mission names, "
    "official abbreviations. Return JSON: {\"terms\": [\"...\"]} with at most 12 items, each at "
    "most 5 words. Do not include explanations."
)


def norm(text: str) -> str:
    return re.sub(r"\s+", " ", text.strip().lower())


def lookup(themes: dict, theme: str):
    """Curated entry for a theme, also matching a simple plural / singular spelling."""
    key = norm(theme)
    for k in (key, key[:-1] if key.endswith("s") else key + "s"):
        if k in themes:
            return themes[k]
    return None


def _variants(theme: str) -> list[str]:
    """Plural / singular form of a one-word theme (a whole-word match would miss it)."""
    w = theme.strip()
    if len(w) >= 5 and w.isalpha():
        return [w[:-1] if w.lower().endswith("s") else w + "s"]
    return []


@dataclass
class ThemeEntry:
    name: str
    aliases: list[str]
    terms: list[str]


@dataclass
class ExpandedTheme:
    theme: str                      # as typed
    canonical: str                  # dictionary name, or the typed theme
    terms: list[str]                # search terms, typed theme first
    source: str                     # "dictionary" | "dictionary+llm" | "llm" | "theme only"
    in_dictionary: bool
    llm_terms: list[str] = field(default_factory=list)


def load_themes(path: Path = THEMES_FILE) -> dict[str, ThemeEntry]:
    """Map every lower-cased name and alias to its entry."""
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))["themes"]
    index: dict[str, ThemeEntry] = {}
    for item in raw:
        entry = ThemeEntry(item["name"], list(item.get("aliases", [])), list(item["terms"]))
        for key in [entry.name, *entry.aliases]:
            index[norm(key)] = entry
    return index


def _clean_terms(terms) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for t in terms:
        if not isinstance(t, str):
            continue
        t = re.sub(r"\s+", " ", t.strip().strip(".,;:\"'"))
        if not t or len(t.split()) > MAX_TERM_WORDS or norm(t) in seen:
            continue
        seen.add(norm(t))
        out.append(t)
    return out


def llm_terms(client: GroqClient | None, theme: str) -> list[str]:
    if client is None:
        return []
    try:
        data = client.chat_json(_SYSTEM, f"Theme: {theme}")
    except LLMUnavailable:
        return []
    terms = data.get("terms")
    return _clean_terms(terms if isinstance(terms, list) else [])[:MAX_LLM_TERMS]


def expand_theme(
    theme: str,
    themes: dict[str, ThemeEntry] | None = None,
    client: GroqClient | None = None,
) -> ExpandedTheme:
    theme = re.sub(r"\s+", " ", theme.strip())
    if not theme:
        raise ValueError("theme is empty")
    themes = load_themes() if themes is None else themes
    entry = lookup(themes, theme)
    extra = llm_terms(client, entry.name if entry else theme)
    base = [theme] + (entry.terms if entry else _variants(theme))
    terms = _clean_terms(base + extra)
    if entry and extra:
        source = "dictionary+llm"
    elif entry:
        source = "dictionary"
    elif extra:
        source = "llm"
    else:
        source = "theme only"
    return ExpandedTheme(theme, entry.name if entry else theme, terms, source, entry is not None,
                         extra)
