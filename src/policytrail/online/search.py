"""Phase 4 orchestration: one theme -> a result for EVERY speech in the window.

    expand -> per-speech hybrid retrieval (BM25 + vectors + RRF) -> absence-audit sweep ->
    cross-encoder scoring -> calibrated gate (+ optional borderline LLM check) -> result

Splitting ``scan`` (scores, no decisions) from ``decide`` (gate applied) lets the calibration code
sweep thresholds over cached scores without re-running any model.
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass, field

from ..index.embed import Embedder
from ..index.loader import IndexHandle
from ..settings import Settings
from .audit import TermHit, sweep_speech
from .expand import ExpandedTheme
from .gate import Gate
from .judge import Judge
from .rerank import Reranker, rerank_text
from .retrieve import candidates_all_speeches, query_vectors

MAX_AUDIT_FORCED = 6  # extra (non-candidate) paragraphs with a literal term hit that get scored
CLOSEST_SHOWN = 3


@dataclass
class ScoredParagraph:
    id: str
    para_no: int
    part: str
    section: str | None
    text: str
    page_start: int
    page_end: int
    score: float                       # cross-encoder logit
    rrf: float = 0.0
    ranks: dict[str, int] = field(default_factory=dict)
    via_audit: bool = False            # scored only because it holds a literal term
    lexical: bool = False              # holds a whole-word (non-fuzzy) theme term
    fused: float = 0.0                 # score + lexical bonus: the value the gate compares


def fuse(scored: list[ScoredParagraph], hits: list[TermHit], bonus: float) -> list[ScoredParagraph]:
    """Add the literal-term bonus and sort best first (the gate and "closest" use ``fused``)."""
    exact = {h.paragraph_id for h in hits if not h.fuzzy}
    for sp in scored:
        sp.lexical = sp.id in exact
        sp.fused = sp.score + (bonus if sp.lexical else 0.0)
    scored.sort(key=lambda sp: (-sp.fused, sp.para_no))
    return scored


def speech_score(scored: list[ScoredParagraph], count_weight: float) -> float:
    """Decision score of a speech: best fused paragraph + weight * log(1 + paragraphs naming a term)."""
    if not scored:
        return float("-inf")
    return scored[0].fused + count_weight * math.log1p(sum(1 for sp in scored if sp.lexical))


@dataclass
class SpeechScan:
    speech_id: str
    label: str
    order: int
    date: str | None
    scored: list[ScoredParagraph]      # best score first
    term_hits: list[TermHit]
    n_paragraphs: int


@dataclass
class AuditNote:
    paragraph_id: str
    para_no: int
    term: str
    matched: str
    fuzzy: bool
    score: float
    counted: bool                      # True when that paragraph is in the result

    @property
    def text(self) -> str:
        if self.counted:
            return f"term '{self.matched}' in para {self.para_no}: counted (score {self.score:.1f})"
        return (f"term '{self.matched}' present in para {self.para_no} but not about the theme "
                f"(score {self.score:.1f})")


@dataclass
class SpeechResult:
    speech_id: str
    label: str
    order: int
    date: str | None
    status: str                        # "mention" | "no_mention"
    confidence: str                    # High | Medium | Low
    paragraphs: list[ScoredParagraph]  # relevant ones, best first, capped
    closest: list[ScoredParagraph]     # the 3 highest-scoring paragraphs (the "Why?" evidence)
    audit: list[AuditNote]
    matched_terms: list[str]
    reason: str
    borderline: list[ScoredParagraph] = field(default_factory=list)


@dataclass
class ThemeResult:
    theme: str
    canonical: str
    terms: list[str]
    expansion_source: str
    speeches: list[SpeechResult]       # one per speech in the window, in date order
    index_version: str
    threshold: float
    band_lo: float
    seconds: float
    judge_calls: int = 0


class RetrievalEngine:
    def __init__(self, handle: IndexHandle, embedder: Embedder, reranker: Reranker,
                 cfg: Settings, gate: Gate | None = None, judge: Judge | None = None):
        self.handle, self.embedder, self.reranker = handle, embedder, reranker
        self.cfg, self.gate, self.judge = cfg, gate, judge
        self._by_speech: dict[str, list[dict]] = {}
        for p in handle.paragraphs:
            self._by_speech.setdefault(p["speech_id"], []).append(p)

    # ------------------------------------------------------------------ scan
    def scan(self, ex: ExpandedTheme) -> list[SpeechScan]:
        r = self.cfg.retrieval
        qv = query_vectors(self.embedder, ex)
        getattr(self.embedder, "release", lambda: None)()  # low-memory mode: free it before re-ranking
        cands = candidates_all_speeches(
            self.handle, qv, bm25_k=r.bm25_top_k, vector_k=r.vector_top_k, rrf_k=r.rrf_k,
            top_n=r.rerank_top_n)
        audit_cfg = self.cfg.absence_audit
        scans = []
        for sid in self.handle.speech_ids():
            paras = self._by_speech[sid]
            by_id = {p["id"]: p for p in paras}
            hits = (sweep_speech(paras, ex.terms, audit_cfg.fuzzy_min_term_length,
                                 audit_cfg.fuzzy_max_edits) if audit_cfg.enabled else [])
            chosen = {c.id: c for c in cands[sid]}
            forced: list[str] = []
            for pid in dict.fromkeys(h.paragraph_id for h in sorted(
                    hits, key=lambda h: h.fuzzy)):  # exact hits first
                if pid not in chosen and len(forced) < MAX_AUDIT_FORCED:
                    forced.append(pid)
            order = [c.id for c in cands[sid]] + forced
            scores = self.reranker.score(ex.canonical, [rerank_text(by_id[i]) for i in order])
            scored = []
            for pid, s in zip(order, scores, strict=True):
                p, c = by_id[pid], chosen.get(pid)
                scored.append(ScoredParagraph(
                    pid, p["para_no"], p["part"], p["section"], p["text"], p["page_start"],
                    p["page_end"], s, c.rrf if c else 0.0, c.ranks if c else {}, c is None))
            fuse(scored, hits, r.lexical_bonus)
            first = paras[0]
            scans.append(SpeechScan(sid, first["label"], first["order"], first.get("date"),
                                    scored, hits, len(paras)))
        return scans

    # ---------------------------------------------------------------- decide
    def decide(self, scan: SpeechScan, theme: str, gate: Gate | None = None,
               judge: Judge | None = None) -> tuple[SpeechResult, int]:
        gate = gate or self.gate
        if gate is None:
            raise ValueError("no gate: calibrate first or pass one")
        judge = judge if judge is not None else self.judge
        max_n = self.cfg.retrieval.max_paragraphs_per_speech
        s_score = speech_score(scan.scored, self.cfg.retrieval.lexical_count_weight)
        mention = gate.passes(s_score)
        border = [sp for sp in scan.scored if gate.lo <= sp.fused < gate.threshold]
        calls = 0
        accepted: list[ScoredParagraph] = []
        if not mention and gate.borderline(s_score) and judge is not None:
            for sp in scan.scored[:3]:  # the three closest only: bounded LLM cost
                calls += 1
                if judge.relevant(theme, sp.text):
                    accepted.append(sp)
        if mention:
            relevant = [sp for sp in scan.scored if sp.fused >= gate.para_floor][:max_n]
            relevant = relevant or scan.scored[:2]
        else:
            relevant = accepted[:max_n]
        counted_ids = {sp.id for sp in relevant}
        status = "mention" if relevant else "no_mention"
        confidence = gate.confidence(s_score if mention else None, s_score, bool(accepted))
        matched = sorted({h.term for h in scan.term_hits if not h.fuzzy},
                         key=lambda t: t.lower())
        by_id = {sp.id: sp for sp in scan.scored}
        notes = [
            AuditNote(h.paragraph_id, by_id[h.paragraph_id].para_no, h.term, h.matched, h.fuzzy,
                      by_id[h.paragraph_id].fused, h.paragraph_id in counted_ids)
            for h in scan.term_hits if h.paragraph_id in by_id]
        notes.sort(key=lambda n: (n.counted, -n.score))
        if status == "mention":
            reason = (f"speech score {s_score:.1f} reached the threshold {gate.threshold:.1f}; "
                      f"{len(relevant)} paragraph(s) returned, best {relevant[0].fused:.1f}")
        else:
            reason = (f"speech score {s_score:.1f} is below the threshold {gate.threshold:.1f}"
                      + (" (inside the borderline band)" if s_score >= gate.lo else ""))
        return SpeechResult(
            scan.speech_id, scan.label, scan.order, scan.date, status, confidence, relevant,
            scan.scored[:CLOSEST_SHOWN], notes, matched, reason, border), calls

    # ------------------------------------------------------------------- run
    def run(self, ex: ExpandedTheme, gate: Gate | None = None,
            judge: Judge | None = None) -> ThemeResult:
        gate = gate or self.gate
        if gate is None:
            raise ValueError("no gate: calibrate first or pass one")
        t0 = time.perf_counter()
        results, calls = [], 0
        try:
            for scan in self.scan(ex):
                res, n = self.decide(scan, ex.canonical, gate, judge)
                results.append(res)
                calls += n
        finally:
            getattr(self.reranker, "release", lambda: None)()
        results.sort(key=lambda r: r.order)
        return ThemeResult(
            ex.theme, ex.canonical, ex.terms, ex.source, results, self.handle.version,
            gate.threshold, gate.lo, time.perf_counter() - t0, calls)
