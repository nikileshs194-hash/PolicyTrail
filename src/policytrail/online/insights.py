"""Read-only views built from the paragraphs already in memory: scheme graph and new-term discovery.

No models, no AI calls: plain counting, so it is cheap on the free host. Results are computed once and kept.
"""

from __future__ import annotations

import re
import threading

_WORD = re.compile(r"[a-z][a-z\-]{3,}")
_LOCK = threading.Lock()
_FILLER = {"also", "shall", "will", "would", "year", "years", "crore", "lakh", "per", "cent", "government",
           "proposed", "propose", "announce", "announced", "scheme", "support", "sector", "development",
           "provide", "provided", "being", "have", "been", "these", "those", "their", "which", "other",
           "more", "most", "such", "over", "under", "into", "from", "this", "that", "with", "than", "rupees",
           "percent", "accordingly", "ways", "route", "budget", "speech", "madam", "sir", "mr", "ms", "minister"}


def scheme_graph(graph, order: list[str]) -> list[dict]:
    """Every named scheme with the paragraphs naming it, per speech, oldest first."""
    rows = []
    for name, by in graph.mentions.items():
        speeches = [s for s in order if s in by]
        if not speeches:
            continue
        rows.append({"scheme": name, "first_in": speeches[0], "speeches": speeches,
                     "paragraphs": {s: sorted(by[s]) for s in speeches},
                     "total": sum(len(by[s]) for s in speeches)})
    rows.sort(key=lambda r: (-len(r["speeches"]), -r["total"], r["scheme"]))
    return rows


# ---------------------------------------------------------------------------------------------- year summary
_UNIT = re.compile(r"(\d+(?:\.\d+)?)\s*(lakh crore|crore|lakh)", re.IGNORECASE)
YEAR_FILE = None   # set lazily: data/cache/year_summaries.json


def _crores(text: str) -> float | None:
    m = _UNIT.search(text.replace(",", ""))
    if not m:
        return None
    n, u = float(m.group(1)), m.group(2).lower()
    return n * 100000 if u == "lakh crore" else n if u == "crore" else n / 100


def _around(text: str, needle: str, span: int = 110) -> str:
    flat = " ".join(text.split())
    i = flat.find(needle.strip())
    if i < 0:
        return flat[: span * 2] + "…"
    a, b = max(0, i - span), min(len(flat), i + len(needle) + span)
    return ("…" if a else "") + flat[a:b] + ("…" if b < len(flat) else "")


def year_facts(speech_id: str, paragraphs: list[dict], graph, order: list[str], atlas: dict | None,
               amounts_of) -> dict | None:
    """Counts taken straight from one speech: its outline, new schemes, biggest figures, top themes."""
    mine = [p for p in paragraphs if p["speech_id"] == speech_id]
    if not mine or speech_id not in order:
        return None
    mine.sort(key=lambda p: p["para_no"])
    sections: dict[str, list[int]] = {}
    for p in mine:
        top = (p.get("section") or "").split(">")[0].strip()
        if top:
            sections.setdefault(top, []).append(p["para_no"])
    outline = sorted(({"section": k, "paragraphs": len(v), "first_para": v[0]} for k, v in sections.items()),
                     key=lambda r: (-r["paragraphs"], r["first_para"]))[:10]
    new_schemes = sorted(
        (s for s, by in graph.mentions.items() if min(by, key=lambda x: graph.order.get(x, 0)) == speech_id),
        key=lambda s: -len(graph.mentions[s][speech_id]))
    figures = []
    for p in mine:
        for a in amounts_of(p):
            v = _crores(a["text"]) if a["kind"] == "money" else None
            if v is not None:
                figures.append((v, a["text"], p))
    figures.sort(key=lambda x: -x[0])
    seen, top_figs = set(), []
    for v, text, p in figures:
        if p["para_no"] in seen:
            continue
        seen.add(p["para_no"])
        top_figs.append({"amount": text, "para_no": p["para_no"], "context": _around(p["text"], text)})
        if len(top_figs) >= 5:
            break
    themes = []
    for t in (atlas or {}).get("themes", []):
        c = t["cells"].get(speech_id)
        if c and c["status"] == "mention":
            themes.append({"theme": t["theme"], "paragraphs": c["paragraphs"]})
    themes.sort(key=lambda t: (-t["paragraphs"], t["theme"]))
    i = order.index(speech_id)
    first = mine[0]
    return {
        "speech_id": speech_id, "label": first["label"], "date": first.get("date"),
        "paragraphs": len(mine), "outline": outline, "sections_total": len(sections),
        "is_first": i == 0,
        "new_schemes": new_schemes[:14], "schemes_named": sum(1 for _, by in graph.mentions.items() if speech_id in by),
        "top_figures": top_figs, "top_themes": themes[:10],
        "prev": order[i - 1] if i > 0 else None, "next": order[i + 1] if i + 1 < len(order) else None,
    }
