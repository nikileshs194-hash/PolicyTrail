"""Threshold calibration with theme-disjoint cross-validation, and the metrics built on it.

A *pair* is one (theme, speech). Its score is the best fused paragraph score in that speech; the
decision is "mention" when the score reaches the threshold T. T is fitted on the training themes
only and applied to held-out themes, so the reported numbers are out-of-fold (no theme is ever
scored with a threshold that saw it).
"""

from __future__ import annotations

from dataclasses import dataclass
from itertools import pairwise

from ..online.search import SpeechScan, speech_score
from .gold import GoldSet
from .stats import cluster_bootstrap_ci, confusion, folds_by_theme, prf

BAND_WIDTH = 2.0     # borderline band = [T - BAND_WIDTH, T)
PLATEAU = 0.015      # balanced-accuracy slack when choosing the middle of the best threshold range


@dataclass
class Pair:
    theme: str
    speech_id: str
    gold: bool
    score: float            # best fused score in the speech
    lexical_top: bool       # the best paragraph holds a whole-word theme term
    gold_best: float | None  # best fused score among the gold paragraphs (None: none retrieved)
    gold_paras: tuple[int, ...] = ()


def build_pairs(scans: dict[str, list[SpeechScan]], gold: GoldSet, count_weight: float = 0.0) -> list[Pair]:
    out = []
    for g in gold.pairs:
        s = next(x for x in scans[g.theme] if x.speech_id == g.speech_id)
        top = s.scored[0] if s.scored else None
        in_gold = [p.fused for p in s.scored if p.para_no in g.paras]
        out.append(Pair(g.theme, g.speech_id, g.mentioned, speech_score(s.scored, count_weight),
                        bool(top and top.lexical), max(in_gold, default=None), g.paras))
    return out


def best_threshold(scores: list[float], labels: list[bool]) -> float:
    """T maximising balanced accuracy; ties resolved to the middle of the tied range."""
    uniq = sorted(set(scores))
    if not uniq:
        raise ValueError("no scores")
    cands = [uniq[0] - 1.0] + [(a + b) / 2 for a, b in pairwise(uniq)] + [uniq[-1] + 1.0]
    pos = sum(labels) or 1
    neg = (len(labels) - sum(labels)) or 1

    def bal(t: float) -> float:
        tp = sum(1 for s, y in zip(scores, labels, strict=True) if y and s >= t)
        tn = sum(1 for s, y in zip(scores, labels, strict=True) if not y and s < t)
        return (tp / pos + tn / neg) / 2

    vals = [bal(t) for t in cands]
    top = max(vals)
    # every T within PLATEAU of the best is equally good on this data; the middle of that range is
    # the most stable choice (a single lucky peak would move a lot between folds)
    plateau = [t for t, v in zip(cands, vals, strict=True) if v >= top - PLATEAU]
    return plateau[len(plateau) // 2]


def cross_validate(pairs: list[Pair], k: int = 5, seed: int = 0) -> tuple[list[bool], list[float]]:
    """Out-of-fold predictions and the threshold used for each pair."""
    folds = folds_by_theme(sorted({p.theme for p in pairs}), k, seed)
    pred: dict[tuple[str, str], bool] = {}
    thr: dict[tuple[str, str], float] = {}
    for held in folds:
        held_set = set(held)
        train = [p for p in pairs if p.theme not in held_set]
        t = best_threshold([p.score for p in train], [p.gold for p in train])
        for p in pairs:
            if p.theme in held_set:
                pred[(p.theme, p.speech_id)] = p.score >= t
                thr[(p.theme, p.speech_id)] = t
    return ([pred[(p.theme, p.speech_id)] for p in pairs],
            [thr[(p.theme, p.speech_id)] for p in pairs])


def decision_metrics(pairs: list[Pair], pred: list[bool], n_boot: int = 2000) -> dict:
    truth = [p.gold for p in pairs]
    c = confusion(truth, pred)
    m = prf(c)
    spec = c["tn"] / (c["tn"] + c["fp"]) if c["tn"] + c["fp"] else 1.0
    out = {**c, **m, "specificity": spec, "balanced_accuracy": (m["recall"] + spec) / 2, "n": len(pairs)}
    clusters: dict[str, list] = {}
    for p, y in zip(pairs, pred, strict=True):
        clusters.setdefault(p.theme, []).append((p.gold, y))

    def stat(name: str):
        def f(items: list) -> float:
            t, y = zip(*items, strict=True)
            cc = confusion(t, y)
            r = prf(cc)
            if name == "balanced_accuracy":
                s = cc["tn"] / (cc["tn"] + cc["fp"]) if cc["tn"] + cc["fp"] else 1.0
                return (r["recall"] + s) / 2
            return r[name]
        return f

    out["ci"] = {n: cluster_bootstrap_ci(clusters, stat(n), n=n_boot)
                 for n in ("precision", "recall", "f1", "accuracy", "balanced_accuracy")}
    return out


def paragraph_recall(pairs: list[Pair], scans: dict[str, list[SpeechScan]], pred: list[bool],
                     floor: float, max_n: int) -> dict:
    """Over gold-mentioned pairs: share of gold paragraphs the gate returns (a missed speech returns none)."""
    found = total = pair_hit = n_pairs = 0
    for p, said_mention in zip(pairs, pred, strict=True):
        if not p.gold:
            continue
        s = next(x for x in scans[p.theme] if x.speech_id == p.speech_id)
        picked = [x for x in s.scored if x.fused >= floor][:max_n] or s.scored[:2]
        returned = {sp.para_no for sp in picked} if said_mention else set()
        hit = len(returned & set(p.gold_paras))
        found, total, n_pairs = found + hit, total + len(p.gold_paras), n_pairs + 1
        pair_hit += hit > 0
    return {"paragraph_recall": found / total if total else 1.0,
            "gold_paragraphs": total, "pairs_with_a_gold_paragraph": pair_hit / n_pairs if n_pairs else 1.0}


def classify_errors(pairs: list[Pair], pred: list[bool], thresholds: list[float]) -> list[dict]:
    """Every out-of-fold error with an automatic cause (labels are reviewed by hand afterwards)."""
    rows = []
    for p, y, t in zip(pairs, pred, thresholds, strict=True):
        if y == p.gold:
            continue
        if p.gold:  # false negative
            if p.gold_best is None:
                cause = "vocabulary: no gold paragraph among the scored candidates"
            elif p.gold_best >= t - BAND_WIDTH:
                cause = "borderline: best gold paragraph just under the threshold"
            else:
                cause = "threshold: gold paragraph scored far below the threshold"
        else:       # false positive
            cause = ("passing mention: the best paragraph names a theme term but is not about it"
                     if p.lexical_top else "semantic: a related paragraph outscored the threshold")
        rows.append({"theme": p.theme, "speech": p.speech_id, "kind": "FN" if p.gold else "FP",
                     "score": round(p.score, 2), "threshold": round(t, 2), "cause": cause})
    return rows
