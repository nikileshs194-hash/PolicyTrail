"""Small statistics toolkit for the retrieval evaluation (no numpy needed for the tests)."""

from __future__ import annotations

import math
import random
from collections.abc import Callable, Sequence


def confusion(truth: Sequence[bool], pred: Sequence[bool]) -> dict[str, int]:
    tp = sum(1 for t, p in zip(truth, pred, strict=True) if t and p)
    fp = sum(1 for t, p in zip(truth, pred, strict=True) if not t and p)
    fn = sum(1 for t, p in zip(truth, pred, strict=True) if t and not p)
    tn = sum(1 for t, p in zip(truth, pred, strict=True) if not t and not p)
    return {"tp": tp, "fp": fp, "fn": fn, "tn": tn}


def prf(c: dict[str, int]) -> dict[str, float]:
    p = c["tp"] / (c["tp"] + c["fp"]) if c["tp"] + c["fp"] else 1.0
    r = c["tp"] / (c["tp"] + c["fn"]) if c["tp"] + c["fn"] else 1.0
    f1 = 2 * p * r / (p + r) if p + r else 0.0
    n = sum(c.values())
    return {"precision": p, "recall": r, "f1": f1, "accuracy": (c["tp"] + c["tn"]) / n if n else 0.0}


def cohens_kappa(a: Sequence[bool], b: Sequence[bool]) -> float:
    n = len(a)
    if n == 0 or n != len(b):
        raise ValueError("need two equally long, non-empty label lists")
    po = sum(1 for x, y in zip(a, b, strict=True) if x == y) / n
    pa, pb = sum(a) / n, sum(b) / n
    pe = pa * pb + (1 - pa) * (1 - pb)
    return 1.0 if pe == 1 else (po - pe) / (1 - pe)


def mcnemar_exact(b: int, c: int) -> float:
    """Two-sided exact p-value; b / c = pairs only system A / only system B got right."""
    n = b + c
    if n == 0:
        return 1.0
    k = min(b, c)
    tail = sum(math.comb(n, i) for i in range(k + 1)) / 2 ** n
    return min(1.0, 2 * tail)


def folds_by_theme(themes: Sequence[str], k: int, seed: int = 0) -> list[list[str]]:
    """Theme-disjoint folds: every theme (all its speeches) lands in exactly one fold."""
    order = sorted(themes)
    random.Random(seed).shuffle(order)
    return [order[i::k] for i in range(k)]


def cluster_bootstrap_ci(clusters: dict[str, list], stat: Callable[[list], float], n: int = 2000,
                         seed: int = 0, alpha: float = 0.05) -> tuple[float, float]:
    """Percentile CI of ``stat`` over items, resampling whole clusters (themes) with replacement."""
    keys = list(clusters)
    rng = random.Random(seed)
    vals = []
    for _ in range(n):
        items: list = []
        for k in (rng.choice(keys) for _ in keys):
            items.extend(clusters[k])
        vals.append(stat(items))
    vals.sort()
    return vals[int(alpha / 2 * n)], vals[min(n - 1, int((1 - alpha / 2) * n))]
