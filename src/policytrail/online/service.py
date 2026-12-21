"""The timeline service: theme -> cited timeline over every speech (Phase 5), with the guardrail
layers of Phase 6 plugged in through ``guard`` / ``verifier`` / ``audit`` when they are provided.

    plan -> [Layer 1 intent] -> expand -> retrieve + gate (Phase 4) -> one generation call per speech
         -> deterministic post-checks -> [Layer 2 word filter, Layer 3 claim check] -> assemble
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict

from ..index.loader import IndexHandle
from ..ingest.schemes import SchemeGraph, build_graph
from ..llm.groq_client import GroqClient
from ..settings import DATA_DIR, Settings
from .expand import ExpandedTheme, expand_theme, load_themes, lookup
from .generate import SpeechGeneration, generate_speech
from .planner import Plan, make_plan
from .provenance import make_receipt
from .search import RetrievalEngine, SpeechResult, ThemeResult

DISCLAIMER = ("PolicyTrail reports only what the Union Budget speeches say, with the paragraph cited. "
              "It does not judge whether an announcement was carried out or whether it worked.")
CACHE_SIZE = 256
PREWARM_FILE = DATA_DIR / "cache" / "prewarmed.json"   # answers computed ahead of time (scripts/prewarm.py)


def _amounts(p: dict) -> list[dict]:
    """Amounts found in a paragraph at ingest: [{text, kind}] (money, percent, count, ...)."""
    return [{"text": a["text"], "kind": a["kind"]} for a in p.get("amounts", []) if isinstance(a, dict)]


_FISCAL = re.compile(r"\b(20\d\d)\s*[-\u2013/]\s*(\d{2})\b")
_PRESENTED = {"2022": ["2022-23"], "2023": ["2023-24"], "2024": ["2024-25-interim", "2024-25"],
              "2025": ["2025-26"], "2026": ["2026-27"]}


def focus_speeches(question: str) -> list[str]:
    """Speeches the question names ("the 2025-26 budget", "interim budget", "Budget 2023"), in date order.
    Empty when it names none, so the full six-speech timeline is shown."""
    q = question.lower()
    found: list[str] = []
    for y1, y2 in _FISCAL.findall(q):
        sid = f"{y1}-{y2}"
        if sid in {"2022-23", "2023-24", "2024-25", "2025-26", "2026-27"}:
            found.append("2024-25-interim" if (sid == "2024-25" and "interim" in q) else sid)
    if not found and "interim" in q:
        found.append("2024-25-interim")
    if not found and "budget" in q:
        for y in re.findall(r"\b(20\d\d)\b", q):
            found += _PRESENTED.get(y, [])
    order = ["2022-23", "2023-24", "2024-25-interim", "2024-25", "2025-26", "2026-27"]
    return [s for s in order if s in set(found)]


def citation(label: str, para_no: int) -> str:
    return f"[{label}, Para {para_no}]"


class TimelineService:
    def __init__(self, engine: RetrievalEngine, cfg: Settings, gen_client: GroqClient | None = None,
                 check_client: GroqClient | None = None, graph: SchemeGraph | None = None,
                 guard=None, verifier=None, audit=None):
        self.engine, self.cfg = engine, cfg
        self.gen_client, self.check_client = gen_client, check_client
        self.small = check_client or gen_client            # expansion / planning / borderline
        self.guard, self.verifier, self.audit = guard, verifier, audit
        self.themes = load_themes()
        self.handle: IndexHandle = engine.handle
        self.graph = graph or build_graph(self.handle.paragraphs)
        self._by_key = {(p["speech_id"], p["para_no"]): p for p in self.handle.paragraphs}
        self._by_id = {p["id"]: p for p in self.handle.paragraphs}
        self._cache: OrderedDict[tuple, dict] = OrderedDict()
        self._lock = threading.Lock()
        # On a weak host (Render free tier) live AI summaries take minutes, so "auto" falls back to
        # quotes-only for themes that have no precomputed answer.
        # Live analysis is the default everywhere. The saved answers are only a fallback when live
        # generation fails or runs past the time budget. Set POLICYTRAIL_PREFER_FAST=1 to serve saved first.
        self._prefer_fast = os.environ.get("POLICYTRAIL_PREFER_FAST", "") == "1"
        self._live_budget = float(os.environ.get("POLICYTRAIL_LIVE_BUDGET_S", "75" if "PORT" in os.environ else "0"))
        self._cache_ttl = float(os.environ.get("POLICYTRAIL_CACHE_TTL_S", "1800"))
        self._cache_at: dict[tuple, float] = {}
        self._live_pool = ThreadPoolExecutor(max_workers=1 if "PORT" in os.environ else 2)
        self._quick = type(engine.reranker).__name__ == "QuickScorer"
        self._prewarmed: dict[tuple[str, str], dict] = {}
        self._load_prewarmed()

    def _load_prewarmed(self) -> None:
        if os.environ.get("POLICYTRAIL_NO_PREWARM") == "1" or not PREWARM_FILE.exists():
            return
        try:
            entries = json.loads(PREWARM_FILE.read_text(encoding="utf-8"))["entries"]
        except (OSError, ValueError, KeyError):
            return
        for e in entries:
            if e.get("index_version") == self.handle.version:  # never serve answers from an older index
                self._prewarmed[(e["canonical"], e["mode"])] = e["value"]

    def _prewarmed_hit(self, theme: str, mode_key: str) -> dict | None:
        entry = lookup(self.themes, theme)
        hit = self._prewarmed.get((entry.name, mode_key)) if entry else None
        return {**hit, "cached": True, "prewarmed": True} if hit is not None else None

    # ------------------------------------------------------------- lookups
    def paragraph(self, speech_id: str, para_no: int) -> dict | None:
        p = self._by_key.get((speech_id, para_no))
        if p is None:
            return None
        nxt, prv = p.get("next_id"), p.get("prev_id")
        by_id = {i: self._by_id[i] for i in (nxt, prv) if i in self._by_id}
        return {
            "speech_id": speech_id, "label": p["label"], "date": p.get("date"), "para_no": para_no,
            "part": p["part"], "section": p["section"], "text": p["text"],
            "page_start": p["page_start"], "page_end": p["page_end"],
            "citation": citation(p["label"], para_no),
            "prev_para_no": by_id[prv]["para_no"] if prv in by_id else None,
            "next_para_no": by_id[nxt]["para_no"] if nxt in by_id else None,
            "schemes": self.graph.schemes_in(speech_id, para_no),
            "amounts": _amounts(p),
        }

    def would_hit_cache(self, question: str, mode: str = "auto") -> bool:
        """True when this exact request is already answered in memory (not counted by the rate limit)."""
        try:
            plan = make_plan(question, None)
            extractive = mode == "extractive" or self.gen_client is None
            for t in plan.themes:
                if extractive and self._prewarmed_hit(t, "extractive"):
                    continue
                if self._prefer_fast and self._prewarmed_hit(t, "llm"):
                    continue
                ex = expand_theme(t, self.themes, None)
                key = (self.handle.version, ex.canonical, tuple(ex.terms), "extractive" if extractive else "llm")
                if key not in self._cache or time.time() - self._cache_at.get(key, 0) >= self._cache_ttl:
                    return False
            return True
        except ValueError:
            return False

    # ------------------------------------------------------------- one theme
    def _expand(self, theme: str) -> ExpandedTheme:
        return expand_theme(theme, self.themes, self.small)

    def _speech_dict(self, res: SpeechResult, gen: SpeechGeneration) -> dict:
        items = []
        scores = {sp.para_no: sp for sp in res.paragraphs}
        for it in sorted(gen.items, key=lambda i: i.para_no):
            p = self._by_key[(res.speech_id, it.para_no)]
            sp = scores.get(it.para_no)
            schemes = self.graph.schemes_in(res.speech_id, it.para_no)
            items.append({
                "para_no": it.para_no, "quote": it.quote, "statement": it.statement,
                "source": it.source, "citation": citation(res.label, it.para_no),
                "part": p["part"], "section": p["section"], "page_start": p["page_start"],
                "page_end": p["page_end"], "amounts": _amounts(p),
                "schemes": [self.graph.tags(s, res.speech_id) for s in schemes],
                "score": round(sp.fused, 2) if sp else None,
                "names_term": bool(sp.lexical) if sp else None,
            })
        return {
            "speech_id": res.speech_id, "label": res.label, "date": res.date, "status": res.status,
            "confidence": res.confidence, "reason": res.reason, "items": items,
            "generation_mode": gen.mode,
            "closest": [{"para_no": c.para_no, "score": round(c.fused, 2),
                         "text": c.text, "citation": citation(res.label, c.para_no)}
                        for c in res.closest] if res.status == "no_mention" else [],
            "audit": [n.text for n in res.audit if not n.counted][:6],
            # the closest paragraphs that were NOT counted: the evidence for "why not these?"
            "near_misses": [{"para_no": c.para_no, "score": round(c.fused, 2), "text": c.text,
                             "citation": citation(res.label, c.para_no)}
                            for c in res.closest if c.para_no not in {i.para_no for i in gen.items}][:3],
            "matched_terms": res.matched_terms,
            "removed": [asdict(d) for d in gen.dropped],
        }

    def theme_timeline(self, theme: str, mode: str = "auto") -> dict:
        extractive = mode == "extractive" or self.gen_client is None
        if not extractive and mode == "auto" and self._prefer_fast:
            hit = self._prewarmed_hit(theme, "llm")
            if hit is not None:
                return hit
            extractive = True
        if extractive:
            hit = self._prewarmed_hit(theme, "extractive")
            if hit is not None:
                return hit
        if extractive or self._live_budget <= 0:
            return self._live_timeline(theme, extractive, degraded=False)
        # Live AI analysis, with a time budget so a slow host never hits the platform's request timeout.
        # If it runs over, the work keeps going in the background (and is cached for the next ask).
        fut = self._live_pool.submit(self._live_timeline, theme, False, False)
        try:
            return fut.result(timeout=self._live_budget)
        except Exception as e:
            saved = self._prewarmed_hit(theme, "llm") or self._prewarmed_hit(theme, "extractive")
            if saved is None:
                if isinstance(e, TimeoutError):
                    return self._live_timeline(theme, True, degraded=True)      # quick quotes-only answer
                raise
            why = "took longer than the time limit" if isinstance(e, TimeoutError) else "could not be completed"
            line = saved["coverage"]["line"]
            return {**saved, "coverage": {**saved["coverage"], "line": (
                f"{line} Live analysis {why} on this free server, so this is a summary saved earlier. "
                "Ask again in a minute for a fresh one.")}}

    def _live_timeline(self, theme: str, extractive: bool, degraded: bool) -> dict:
        ex = expand_theme(theme, self.themes, None) if degraded else self._expand(theme)
        key = (self.handle.version, ex.canonical, tuple(ex.terms), "extractive" if extractive else "llm")
        with self._lock:
            hit = self._cache.get(key)
            if hit is not None and time.time() - self._cache_at.get(key, 0) < self._cache_ttl:
                self._cache.move_to_end(key)
                return {**hit, "cached": True}
        t0 = time.perf_counter()
        result: ThemeResult = self.engine.run(ex)
        t_retrieval = time.perf_counter() - t0
        # two at a time: six parallel calls blow the free tier's per-minute token limit and most fall back to quotes
        with ThreadPoolExecutor(max_workers=6 if extractive else 2) as pool:
            gens = list(pool.map(lambda r: generate_speech(
                self.gen_client, ex.canonical, r.paragraphs, ex.terms, extractive), result.speeches))
        calls = sum(g.calls for g in gens) + result.judge_calls
        if self.audit is not None:
            for r, g in zip(result.speeches, gens, strict=True):
                for d in g.dropped:
                    self.audit.log("L0-post-check", d.reason, ex.canonical,
                                   f"[{r.label}, Para {d.para_no}] {d.text}"[:300], d.reason)
        speeches = [self._speech_dict(r, g) for r, g in zip(result.speeches, gens, strict=True)]
        if self.verifier is not None:
            calls += self.verifier.apply(ex.canonical, speeches, self._by_key)
        with_mentions = sum(1 for s in speeches if s["status"] == "mention")
        mode_used = "extractive" if all(
            s["generation_mode"].startswith("extractive") for s in speeches if s["items"]) else "llm"
        out = {
            "theme": theme, "canonical_theme": ex.canonical, "answer_mode": mode_used,
            "expanded_terms": ex.terms, "expansion_source": ex.source,
            "coverage": {"speeches": len(speeches), "with_mentions": with_mentions,
                         "line": f"Searched all {len(speeches)} speeches: {with_mentions} mention "
                                 f"this theme, {len(speeches) - with_mentions} do not."
                                 + (" Quick mode on this host: a speech counts only when a paragraph "
                                    "literally names the theme." if self._quick else "")},
            "speeches": speeches, "disclaimer": DISCLAIMER, "index_version": self.handle.version,
            "receipt": make_receipt(self.cfg, self.handle.meta, mode_used, result.threshold,
                                    result.band_lo),
            "timings": {"retrieval_s": round(t_retrieval, 2),
                        "total_s": round(time.perf_counter() - t0, 2)},
            "llm_calls": calls, "cached": False,
        }
        with self._lock:
            self._cache[key] = out
            self._cache_at[key] = time.time()
            while len(self._cache) > CACHE_SIZE:
                old, _ = self._cache.popitem(last=False)
                self._cache_at.pop(old, None)
        return out

    # -------------------------------------------------------------- question
    def answer(self, question: str, mode: str = "auto") -> dict:
        """Full path for a user question: guard (Phase 6) -> plan -> one or more theme timelines."""
        refusal = None
        original = question
        if self.guard is not None:
            verdict = self.guard.check(question)
            if verdict.reference:
                return self._reference(*verdict.reference)
            if verdict.label != "ok" and not verdict.theme:
                return {"status": "refused", "label": verdict.label, "message": verdict.message,
                        "timelines": []}
            refusal = verdict if verdict.label != "ok" else None
            question = verdict.theme or question
        plan: Plan = make_plan(question, self.small)
        timelines = [self.theme_timeline(t, mode) for t in plan.themes]
        out: dict = {"status": "ok", "plan": {"themes": plan.themes, "mode": plan.mode,
                                               "source": plan.source,
                                               "focus": focus_speeches(original)}, "timelines": timelines}
        if plan.mode == "intersection" and len(timelines) > 1:
            out["intersection"] = [
                s["speech_id"] for s in timelines[0]["speeches"]
                if all(next(x for x in t["speeches"] if x["speech_id"] == s["speech_id"])["status"]
                       == "mention" for t in timelines)]
        if refusal is not None:
            out.update({"status": "refused_with_timeline", "label": refusal.label,
                        "message": refusal.message})
        return out

    def _reference(self, speech_id: str, para_no: int) -> dict:
        """"Para N of Budget Y": return that paragraph verbatim, or a clear not-found. Never invents text."""
        p = self.paragraph(speech_id, para_no)
        if p is None:
            msg = (f"Paragraph {para_no} of the {speech_id} Budget speech was not found. "
                   "Nothing is shown for references that do not exist in the speeches.")
            if self.audit is not None:
                self.audit.log("L1-intent", "fake reference", None, f"{speech_id} para {para_no}",
                               "paragraph does not exist")
            return {"status": "not_found", "message": msg, "timelines": []}
        return {"status": "paragraph", "paragraph": p, "timelines": [],
                "message": "The paragraph is shown verbatim; nothing has been added to it."}

    def atlas(self) -> dict:
        from ..index.atlas import load_atlas

        return load_atlas(self.handle)
