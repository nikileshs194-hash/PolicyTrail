"""`policytrail eval-retrieval`: calibrate the gate, measure retrieval, write eval/retrieval_report.md."""

from __future__ import annotations

import json
import re
import statistics
import time
from datetime import UTC, datetime
from pathlib import Path

from ..index.vectordb import vector_search
from ..online.expand import expand_theme, load_themes
from ..online.factory import make_engine
from ..online.gate import Gate
from ..online.retrieve import candidates_all_speeches, query_vectors
from ..online.search import RetrievalEngine
from ..settings import ROOT, Settings
from .calibrate import (
    BAND_WIDTH,
    best_threshold,
    build_pairs,
    classify_errors,
    cross_validate,
    decision_metrics,
    paragraph_recall,
)
from .gold import GoldSet, load_gold, load_second_labeler
from .scans import scans_for
from .stats import cohens_kappa, mcnemar_exact

TOP_K = 8


def _fmt_ci(m: dict, name: str) -> str:
    lo, hi = m["ci"][name]
    return f"{m[name]:.3f} [{lo:.3f}, {hi:.3f}]"


# --------------------------------------------------------------------------- ablation
def _ablation_sets(engine: RetrievalEngine, themes, gold: GoldSet, scans) -> dict[str, dict]:
    """variant -> {(theme, speech): returned paragraph numbers (top TOP_K)}."""
    r = engine.cfg.retrieval
    out: dict[str, dict] = {v: {} for v in "ABCDE"}
    nums = {p["id"]: p["para_no"] for p in engine.handle.paragraphs}
    for ex in themes:
        qv = query_vectors(engine.embedder, ex)
        # A: one global vector search over all speeches, then grouped back per speech
        glob = vector_search(engine.handle.qdrant(), qv.theme, None, TOP_K * len(gold.speeches))
        by_speech: dict[str, list[int]] = {}
        sid_of = {p["id"]: p["speech_id"] for p in engine.handle.paragraphs}
        for pid, _ in glob:
            by_speech.setdefault(sid_of[pid], []).append(nums[pid])
        for sid in gold.speeches:
            out["A"][(ex.canonical, sid)] = set(by_speech.get(sid, [])[:TOP_K])
        for key, kw in (("B", dict(use_bm25=False, use_expansion=False)),
                        ("C", dict(use_bm25=True, use_expansion=False)),
                        ("D", dict(use_bm25=True, use_expansion=True))):
            cands = candidates_all_speeches(engine.handle, qv, bm25_k=r.bm25_top_k,
                                            vector_k=r.vector_top_k, rrf_k=r.rrf_k, top_n=TOP_K, **kw)
            for sid, lst in cands.items():
                out[key][(ex.canonical, sid)] = {nums[c.id] for c in lst}
        for s in scans[ex.canonical]:
            out["E"][(ex.canonical, s.speech_id)] = {p.para_no for p in s.scored[:TOP_K]}
    return out


def _ablation_table(sets: dict[str, dict], gold: GoldSet) -> tuple[list[str], dict]:
    names = {"A": "A  global vector top-k (no per-speech split)",
             "B": "B  per-speech vector search",
             "C": "C  + BM25 hybrid (RRF)",
             "D": "D  + theme expansion",
             "E": "E  + cross-encoder rerank and lexical bonus"}
    mentioned = [g for g in gold.pairs if g.mentioned]
    hit: dict[str, list[bool]] = {}
    lines = ["| variant | speeches with a gold paragraph in top-8 | gold paragraph recall@8 | vs previous (McNemar p) |",
             "|---|---|---|---|"]
    prev = None
    for v in "ABCDE":
        h = [bool(sets[v][(g.theme, g.speech_id)] & set(g.paras)) for g in mentioned]
        hit[v] = h
        rec_num = sum(len(sets[v][(g.theme, g.speech_id)] & set(g.paras)) for g in mentioned)
        rec_den = sum(len(g.paras) for g in mentioned)
        p = "-"
        if prev:
            b = sum(1 for x, y in zip(hit[prev], h, strict=True) if x and not y)
            c = sum(1 for x, y in zip(hit[prev], h, strict=True) if y and not x)
            p = f"{mcnemar_exact(b, c):.3f} (+{c}/-{b})"
        lines.append(f"| {names[v]} | {sum(h)}/{len(h)} = {sum(h) / len(h):.3f} | "
                     f"{rec_num / rec_den:.3f} | {p} |")
        prev = v
    return lines, hit


# --------------------------------------------------------------------------- misc checks
def _latency(data_dir: Path, cfg: Settings, themes, gate: Gate, n: int = 6) -> dict:
    eng = make_engine(data_dir, cfg, calibrated=False, fast=False, use_llm=False)
    try:
        eng.run(themes[0], gate)                       # warm-up (model load, first query)
        times = []
        for ex in themes[1:n + 1]:
            t = time.perf_counter()
            res = eng.run(ex, gate)
            times.append(time.perf_counter() - t)
            assert len(res.speeches) == len(eng.handle.speech_ids())
        return {"mean": statistics.mean(times), "max": max(times), "n": len(times)}
    finally:
        eng.handle.close()


def _absence_audit_check(engine: RetrievalEngine, themes, scans, gate: Gate) -> dict:
    no_mention = with_hit = explained = 0
    for ex in themes:
        for s in scans[ex.canonical]:
            res, _ = engine.decide(s, ex.canonical, gate)
            if res.status != "no_mention":
                continue
            no_mention += 1
            if any(not h.fuzzy for h in s.term_hits):
                with_hit += 1
                explained += any(not n.counted for n in res.audit)
    return {"no_mention": no_mention, "with_literal_hit": with_hit, "explained": explained}


def _theme_row(engine, ex, scans, gate, gold: GoldSet) -> list[str]:
    cells = []
    for s in sorted(scans[ex.canonical], key=lambda s: s.order):
        res, _ = engine.decide(s, ex.canonical, gate)
        g = gold.label(ex.canonical, s.speech_id)
        mark = "ok" if (res.status == "mention") == g.mentioned else "WRONG"
        cells.append(f"{s.speech_id}: {res.status} ({res.confidence}) {mark}")
    return cells


# --------------------------------------------------------------------------- main
def write_thresholds(config_path: Path, threshold: float, band: tuple[float, float]) -> None:
    text = config_path.read_text(encoding="utf-8")
    text = re.sub(r"(?m)^(\s*relevance_threshold:).*$", rf"\g<1> {threshold:.2f}   # calibrated (eval-retrieval)", text)
    text = re.sub(r"(?m)^(\s*borderline_band:).*$", rf"\g<1> [{band[0]:.2f}, {band[1]:.2f}]", text)
    config_path.write_text(text, encoding="utf-8")


def run_eval(data_dir: Path, cfg: Settings, write_config: bool = False,
             report_path: Path | None = None, n_boot: int = 2000, latency: bool = True) -> str:
    gold = load_gold(ROOT / "eval" / "gold.yaml")
    theme_dict = load_themes()
    themes = [expand_theme(t, theme_dict) for t in gold.themes]
    engine = make_engine(data_dir, cfg, calibrated=False, fast=True, use_llm=False)
    try:
        scans = scans_for(engine, themes, data_dir, progress=print)
        pairs = build_pairs(scans, gold, cfg.retrieval.lexical_count_weight)
        pred, thr = cross_validate(pairs, k=5, seed=0)
        oof = decision_metrics(pairs, pred, n_boot=n_boot)
        final_t = best_threshold([p.score for p in pairs], [p.gold for p in pairs])
        gate = Gate(final_t, final_t - BAND_WIDTH, cfg.retrieval.paragraph_floor)
        prec = paragraph_recall(pairs, scans, pred, cfg.retrieval.paragraph_floor,
                                cfg.retrieval.max_paragraphs_per_speech)
        errors = classify_errors(pairs, pred, thr)
        fn_all = [p for p in pairs if p.gold]
        fp_band = sum(1 for p in pairs if not p.gold and gate.threshold - BAND_WIDTH <= p.score < gate.threshold)
        fn_band = sum(1 for p in fn_all if gate.threshold - BAND_WIDTH <= p.score < gate.threshold)
        sets = _ablation_sets(engine, themes, gold, scans)
        abl_lines, _ = _ablation_table(sets, gold)
        audit = _absence_audit_check(engine, themes, scans, gate)
        ai = next(ex for ex in themes if ex.canonical == "Artificial Intelligence")
        ai_row = _theme_row(engine, ai, scans, gate, gold)
        kappa_txt = _kappa_text(gold)
    finally:
        engine.handle.close()
    lat = _latency(data_dir, cfg, themes, gate) if latency else None  # second engine: first is closed

    L: list[str] = ["# Retrieval report (Phase 4)", "",
                    f"Gold set: {len(gold.themes)} themes x {len(gold.speeches)} speeches = {len(pairs)} pairs "
                    f"({sum(p.gold for p in pairs)} mention, {sum(not p.gold for p in pairs)} no mention). "
                    "One AI-assisted labeler (see eval/gold.yaml); labels were fixed before any threshold was tuned.", "",
                    "## Gate", "",
                    f"Fused score = cross-encoder logit + {cfg.retrieval.lexical_bonus:g} when the paragraph holds a "
                    f"whole-word theme term. Speech score = best fused paragraph + "
                    f"{cfg.retrieval.lexical_count_weight:g} x ln(1 + paragraphs naming a term); a speech is a "
                    f"*mention* when that score reaches T. A mention returns paragraphs at or above "
                    f"{cfg.retrieval.paragraph_floor:g} (max {cfg.retrieval.max_paragraphs_per_speech}).", "",
                    f"* Calibrated on all 30 themes: **T = {final_t:.2f}**, borderline band "
                    f"[{final_t - BAND_WIDTH:.2f}, {final_t:.2f})",
                    f"* In the band: {fn_band} of {len(fn_all)} mentioned pairs and {fp_band} of "
                    f"{len(pairs) - len(fn_all)} no-mention pairs (what the optional Groq yes/no can still fix).",
                    f"* The lexical bonus ({cfg.retrieval.lexical_bonus:g}), count weight "
                    f"({cfg.retrieval.lexical_count_weight:g}) and paragraph floor ({cfg.retrieval.paragraph_floor:g}) "
                    "were picked by looking at all 180 pairs, so the out-of-fold numbers below are slightly "
                    "optimistic; only the threshold itself is cross-validated.", "",
                    "## Out-of-fold decision quality (5 folds, theme-disjoint)", "",
                    "Threshold fitted on 4 folds of themes, applied to the 5th. 95% intervals resample whole themes "
                    "(2000 bootstrap draws), because the 6 speeches of one theme are not independent.", "",
                    "| metric | value [95% CI] |", "|---|---|"]
    for n in ("precision", "recall", "f1", "accuracy", "balanced_accuracy"):
        L.append(f"| {n.replace('_', ' ')} | {_fmt_ci(oof, n)} |")
    L += [f"| specificity (no-mention correct) | {oof['specificity']:.3f} |", "",
          f"Confusion: TP {oof['tp']}, FP {oof['fp']}, FN {oof['fn']}, TN {oof['tn']}. "
          f"Always answering \"mention\" would score accuracy {sum(p.gold for p in pairs) / len(pairs):.3f}.", "",
          "## Paragraphs", "",
          f"* Gold paragraph recall (gate output, max {cfg.retrieval.max_paragraphs_per_speech} per speech, out-of-fold "
          f"thresholds): **{prec['paragraph_recall']:.3f}** of {prec['gold_paragraphs']} gold paragraphs; "
          f"{prec['pairs_with_a_gold_paragraph']:.3f} of mentioned pairs return at least one.",
          "* Gold paragraphs were chosen from the top retrieved candidates, so this is recall against *reviewed "
          "candidates*, not against an exhaustive read of every speech.", "",
          "## Ablation (what each stage adds)", "",
          f"Top-{TOP_K} paragraphs per speech for the {sum(g.mentioned for g in gold.pairs)} mentioned pairs. "
          "McNemar is exact, on the per-pair hit/miss change versus the row above.", ""] + abl_lines
    L += ["", "## Checks", "",
          f"* Every speech present: the engine returned one result per speech ({len(gold.speeches)}) for every "
          "timed theme run.",
          f"* Absence audit: of {audit['no_mention']} \"No mention\" results, {audit['with_literal_hit']} still had a "
          f"literal theme term in the speech; {audit['explained']} of those list it in the audit notes.",
          "* Artificial Intelligence row: " + "; ".join(ai_row), ""]
    if lat:
        L.append(f"* Latency (scan + gate, serving profile, excl. any Groq call): mean {lat['mean']:.1f} s, "
                 f"max {lat['max']:.1f} s over {lat['n']} themes (target < 3 s).")
    L += ["", "## Second labeler", "", kappa_txt, "", "## Out-of-fold errors", "",
          "| kind | theme | speech | score | T | automatic cause |", "|---|---|---|---|---|---|"]
    for e in errors:
        L.append(f"| {e['kind']} | {e['theme']} | {e['speech']} | {e['score']} | {e['threshold']} | {e['cause']} |")
    from collections import Counter
    causes = Counter(e["cause"].split(":")[0] for e in errors)
    L += ["", "Causes: " + ", ".join(f"{k} {v}" for k, v in sorted(causes.items())) + ".", ""]
    report = "\n".join(L)
    path = report_path or ROOT / "eval" / "retrieval_report.md"
    path.parent.mkdir(exist_ok=True)
    path.write_text(report, encoding="utf-8")
    if report_path is None:        # machine-readable copy for GET /api/evaluation
        _write_json("retrieval.json", {
            "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "gold": {"themes": len(gold.themes), "speeches": len(gold.speeches), "pairs": len(pairs),
                     "mention": sum(p.gold for p in pairs), "no_mention": sum(not p.gold for p in pairs)},
            "threshold": round(final_t, 3), "band": [round(final_t - BAND_WIDTH, 3), round(final_t, 3)],
            "metrics": {n: {"value": oof[n], "ci": list(oof["ci"][n])}
                        for n in ("precision", "recall", "f1", "accuracy", "balanced_accuracy")},
            "specificity": oof["specificity"],
            "confusion": {k: oof[k] for k in ("tp", "fp", "fn", "tn")},
            "majority_baseline": sum(p.gold for p in pairs) / len(pairs),
            "paragraph_recall": prec["paragraph_recall"], "gold_paragraphs": prec["gold_paragraphs"],
            "ablation": _ablation_rows(abl_lines),
            "absence_audit": audit, "ai_row": ai_row,
            "latency": lat, "second_labeler": kappa_txt,
            "errors": errors,
        })
    if write_config:
        write_thresholds(ROOT / "config" / "policytrail.yaml", final_t, (final_t - BAND_WIDTH, final_t))
    return report


def _ablation_rows(lines: list[str]) -> list[dict]:
    rows = []
    for ln in lines[2:]:
        cells = [c.strip() for c in ln.strip().strip("|").split("|")]
        rows.append({"variant": cells[0], "speeches_hit": cells[1], "recall_at_8": float(cells[2]),
                     "vs_previous": cells[3]})
    return rows


def _write_json(name: str, data: dict) -> None:
    out = ROOT / "eval" / "results"
    out.mkdir(parents=True, exist_ok=True)
    (out / name).write_text(json.dumps(data, indent=2, default=str), encoding="utf-8")


def _kappa_text(gold: GoldSet) -> str:
    path = ROOT / "eval" / "gold_second_labeler.yaml"
    if not path.exists():
        return "No second-labeler file (eval/gold_second_labeler.yaml)."
    second = load_second_labeler(path)
    if not second:
        return ("Pending: eval/gold_second_labeler.yaml holds 36 pairs (20%) for a second person to label without "
                "looking at the gold file. Fill them in and re-run `policytrail eval-retrieval`; Cohen's kappa is "
                "then reported here.")
    keys = sorted(second)
    a = [gold.label(*k).mentioned for k in keys]
    b = [second[k] for k in keys]
    agree = sum(x == y for x, y in zip(a, b, strict=True))
    return f"{len(keys)} pairs: agreement {agree}/{len(keys)}, Cohen's kappa = {cohens_kappa(a, b):.2f}."
