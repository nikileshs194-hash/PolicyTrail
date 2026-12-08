"""Phase 4: expansion, audit, gate, fusion, calibration, statistics, Groq wrapper, search (fakes)."""

from __future__ import annotations

import json
import types
from pathlib import Path

import numpy as np
import pytest

from policytrail.evaluation.calibrate import (
    Pair,
    best_threshold,
    classify_errors,
    cross_validate,
    decision_metrics,
)
from policytrail.evaluation.gold import load_gold
from policytrail.evaluation.stats import (
    cluster_bootstrap_ci,
    cohens_kappa,
    confusion,
    folds_by_theme,
    mcnemar_exact,
)
from policytrail.llm.groq_client import GroqClient, LLMUnavailable
from policytrail.online.audit import fuzzy_hits, sweep_speech, whole_word_hits
from policytrail.online.expand import expand_theme, llm_terms, load_themes
from policytrail.online.gate import Gate
from policytrail.online.judge import LLMJudge
from policytrail.online.retrieve import rrf
from policytrail.online.search import ScoredParagraph, SpeechScan, fuse, speech_score
from policytrail.settings import ROOT


# ---------------------------------------------------------------- expansion
def test_dictionary_has_thirty_themes_with_terms():
    themes = load_themes()
    names = {e.name for e in themes.values()}
    assert len(names) >= 30
    assert all(e.terms for e in themes.values())


def test_expand_uses_dictionary_and_alias():
    themes = load_themes()
    ex = expand_theme("AI", themes)
    assert ex.in_dictionary and ex.canonical == "Artificial Intelligence"
    assert ex.terms[0] == "AI" and "artificial intelligence" in [t.lower() for t in ex.terms]
    assert ex.source == "dictionary"


def test_unknown_theme_uses_theme_only():
    ex = expand_theme("Beekeeping subsidies", load_themes())
    assert ex.source == "theme only" and ex.terms == ["Beekeeping subsidies"] and not ex.in_dictionary


def test_empty_theme_rejected():
    with pytest.raises(ValueError):
        expand_theme("   ", load_themes())


def _resp(payload):
    msg = types.SimpleNamespace(content=json.dumps(payload))
    return types.SimpleNamespace(choices=[types.SimpleNamespace(message=msg)],
                                 usage=types.SimpleNamespace(prompt_tokens=10, completion_tokens=5))


def test_llm_expansion_is_capped_and_cleaned():
    terms = [f"term {i}" for i in range(30)] + ["a b c d e f g", 5, "Term 1"]
    client = GroqClient("m", "k", transport=lambda *a: _resp({"terms": terms}))
    out = llm_terms(client, "x")
    assert len(out) == 12 and "a b c d e f g" not in out
    ex = expand_theme("Railways", load_themes(), client)
    assert ex.source == "dictionary+llm" and len(ex.llm_terms) == 12


def test_llm_failure_falls_back_to_dictionary():
    def boom(*a):
        raise RuntimeError("down")

    client = GroqClient("m", "k", transport=boom, max_retries=1, sleep=lambda s: None)
    assert expand_theme("Railways", load_themes(), client).source == "dictionary"


# ---------------------------------------------------------------- groq client
def test_groq_cache_retry_and_usage(tmp_path):
    calls = []

    class Err(Exception):
        status_code = 429
        response = types.SimpleNamespace(headers={"retry-after": "3"})

    def transport(model, messages, fmt, timeout):
        calls.append(1)
        if len(calls) == 1:
            raise Err()
        return _resp({"ok": True})

    waits = []
    c = GroqClient("m", "k", cache_path=tmp_path / "c.jsonl", transport=transport, sleep=waits.append)
    assert c.chat_json("s", "u") == {"ok": True}
    assert waits == [3.0] and c.usage.retries == 1 and c.usage.requests == 2
    assert c.chat_json("s", "u") == {"ok": True} and c.usage.cache_hits == 1 and len(calls) == 2
    c2 = GroqClient("m", "k", cache_path=tmp_path / "c.jsonl", transport=transport)  # cache on disk
    c2.chat_json("s", "u")
    assert len(calls) == 2


def test_groq_daily_limit_fails_fast_and_blocks_other_clients():
    from policytrail.llm import groq_client

    now = [1000.0]
    calls = []

    class TPD(Exception):
        status_code = 429
        response = types.SimpleNamespace(headers={"retry-after": "120"})

        def __str__(self):
            return "Rate limit reached for model on tokens per day (TPD): Limit 200000"

    def transport(*a):
        calls.append(1)
        raise TPD()

    waits = []
    a = GroqClient("tpd-model", "k", transport=transport, sleep=waits.append, clock=lambda: now[0])
    with pytest.raises(LLMUnavailable):
        a.chat_json("s", "u")
    assert len(calls) == 1 and waits == []  # no retries, no sleeping
    b = GroqClient("tpd-model", "k", transport=transport, sleep=waits.append, clock=lambda: now[0])
    with pytest.raises(LLMUnavailable, match="rate-limited"):
        b.chat_json("s", "other")
    assert len(calls) == 1  # second client never called Groq
    now[0] += 121
    with pytest.raises(LLMUnavailable):
        b.chat_json("s", "other")
    assert len(calls) == 2  # tried again after the hold
    groq_client._BLOCKED.pop("tpd-model", None)


def test_groq_long_retry_after_fails_fast():
    from policytrail.llm import groq_client

    class Slow(Exception):
        status_code = 429
        response = types.SimpleNamespace(headers={"retry-after": "45"})

    n = []

    def t(*a):
        n.append(1)
        raise Slow()

    with pytest.raises(LLMUnavailable):
        GroqClient("slow-model", "k", transport=t, sleep=lambda s: None).chat_json("s", "u")
    assert len(n) == 1
    groq_client._BLOCKED.pop("slow-model", None)


def test_groq_without_key_raises():
    with pytest.raises(LLMUnavailable):
        GroqClient("m", "").chat_json("s", "u")


def test_groq_client_error_not_retried():
    class Bad(Exception):
        status_code = 400

    n = []

    def t(*a):
        n.append(1)
        raise Bad()

    with pytest.raises(LLMUnavailable):
        GroqClient("m", "k", transport=t, sleep=lambda s: None).chat_json("s", "u")
    assert len(n) == 1


def test_judge_returns_none_on_garbage():
    c = GroqClient("m", "k", transport=lambda *a: _resp({"relevant": "maybe"}))
    assert LLMJudge(c).relevant("t", "p") is None
    c = GroqClient("m", "k", transport=lambda *a: _resp({"relevant": True}))
    assert LLMJudge(c).relevant("t", "p") is True


# ---------------------------------------------------------------- audit
def test_whole_word_not_substring():
    assert whole_word_hits("Rail transport grows", ["AI"]) == []
    assert whole_word_hits("Use of AI in farms", ["AI"])
    assert whole_word_hits("Centres of excellence in Artificial-Intelligence", ["artificial intelligence"])


def test_fuzzy_only_for_long_terms():
    assert fuzzy_hits("semiconducter fabs", ["semiconductor"], 6, 1)
    assert not fuzzy_hits("sta rtup", ["AI"], 6, 1)
    assert not fuzzy_hits("cat", ["car"], 6, 1)


def test_sweep_speech_marks_fuzzy():
    paras = [{"id": "a", "text": "Semiconductor fabs are key", "section": None},
             {"id": "b", "text": "semiconducter plans", "section": None},
             {"id": "c", "text": "nothing here", "section": None}]
    hits = sweep_speech(paras, ["semiconductor"], 6, 1)
    by = {h.paragraph_id: h.fuzzy for h in hits}
    assert by.get("a") is False and by.get("b") is True and "c" not in by


# ---------------------------------------------------------------- gate
def test_gate_levels_and_confidence():
    g = Gate(5.0, 3.0)
    assert g.passes(5.0) and not g.passes(4.9) and g.borderline(4.0) and not g.borderline(5.0)
    assert g.confidence(8.0, 8.0) == "High" and g.confidence(5.5, 5.5) == "Medium"
    assert g.confidence(None, 4.0) == "Low" and g.confidence(None, -3.0) == "High"
    assert g.confidence(None, 0.0, borderline_accepted=True) == "Low"
    with pytest.raises(ValueError):
        Gate(1.0, 2.0)


def test_uncalibrated_gate_refused():
    from policytrail.online.gate import gate_from_settings

    cfg = types.SimpleNamespace(relevance_threshold=None, borderline_band=None, paragraph_floor=-3.0)
    with pytest.raises(ValueError, match="eval-retrieval"):
        gate_from_settings(cfg)


# ---------------------------------------------------------------- fusion
def test_rrf_scores():
    s = rrf([["a", "b"], ["b", "c"]], k=60)
    assert s["b"] > s["a"] > s["c"] and s["b"] == pytest.approx(1 / 62 + 1 / 61)


def _sp(i, score, lexical=False):
    p = ScoredParagraph(i, int(i[1:]), "A", None, "t", 1, 1, score)
    p.lexical = lexical
    return p


def test_fuse_adds_bonus_and_sorts():
    from policytrail.online.audit import TermHit

    sp = [_sp("p1", 1.0), _sp("p2", -3.0)]
    fuse(sp, [TermHit("p2", "x", "x", False), TermHit("p1", "y", "y", True)], 6.0)
    assert [p.id for p in sp] == ["p2", "p1"] and sp[0].fused == 3.0 and sp[1].fused == 1.0  # fuzzy: no bonus


def test_speech_score_counts_lexical_paragraphs():
    a = [_sp("p1", 0), _sp("p2", 0)]
    for p in a:
        p.fused = p.score
    a[0].lexical = a[1].lexical = True
    assert speech_score(a, 4.0) == pytest.approx(4.0 * np.log(3))
    assert speech_score([], 4.0) == float("-inf")


# ---------------------------------------------------------------- statistics
def test_kappa_and_mcnemar():
    assert cohens_kappa([True, False, True, False], [True, False, True, False]) == 1.0
    assert cohens_kappa([True, True, False, False], [True, False, True, False]) == 0.0
    assert mcnemar_exact(0, 0) == 1.0 and mcnemar_exact(10, 0) < 0.01 and mcnemar_exact(5, 5) == 1.0


def test_folds_are_theme_disjoint_and_cover():
    themes = [f"t{i}" for i in range(30)]
    folds = folds_by_theme(themes, 5)
    assert all(len(f) == 6 for f in folds) and sorted(x for f in folds for x in f) == sorted(themes)


def test_bootstrap_ci_brackets_estimate():
    clusters = {f"t{i}": [1.0, 0.0] for i in range(20)}
    lo, hi = cluster_bootstrap_ci(clusters, lambda xs: sum(xs) / len(xs), n=300)
    assert lo <= 0.5 <= hi and confusion([True, False], [True, True])["fp"] == 1


# ---------------------------------------------------------------- calibration
def _pairs():
    out = []
    for t in range(10):
        for s in range(6):
            gold = s < 4
            out.append(Pair(f"t{t}", f"s{s}", gold, 5.0 + s * 0.0 if gold else -4.0, gold, 5.0 if gold else None))
    return out


def test_threshold_separates_clean_data():
    pairs = _pairs()
    t = best_threshold([p.score for p in pairs], [p.gold for p in pairs])
    assert -4.0 < t <= 5.0
    pred, _thr = cross_validate(pairs, k=5)
    m = decision_metrics(pairs, pred, n_boot=50)
    assert m["accuracy"] == 1.0 and set(m["ci"]) >= {"precision", "recall", "f1"}


def test_classify_errors_causes():
    p = [Pair("a", "s", True, -5.0, False, None), Pair("b", "s", False, 9.0, True, None),
         Pair("c", "s", True, 4.0, True, 4.0)]
    rows = classify_errors(p, [False, True, False], [5.0, 5.0, 5.0])
    causes = [r["cause"].split(":")[0] for r in rows]
    assert causes == ["vocabulary", "passing mention", "borderline"]


# ---------------------------------------------------------------- gold files
def test_gold_set_is_complete_and_consistent():
    gold = load_gold(ROOT / "eval" / "gold.yaml")
    assert len(gold.themes) == 30 and len(gold.speeches) == 6 and len(gold.pairs) == 180
    assert {t for t in gold.themes} <= {e.name for e in load_themes().values()}
    kinds = {"mention": sum(p.mentioned for p in gold.pairs)}
    assert 100 < kinds["mention"] < 180


def test_second_labeler_sheet_hides_answers():
    sheet = ROOT / "eval" / "gold_second_labeler.yaml"
    text = sheet.read_text(encoding="utf-8")
    assert text.count("theme:") == 36 and "paras" not in text


# ---------------------------------------------------------------- engine with fakes
class FakeEmbedder:
    def embed_query(self, text):
        return np.ones(4, dtype=np.float32)


class FakeReranker:
    model_name = "fake"

    def score(self, query, docs):
        return [5.0 if "relevant" in d else -9.0 for d in docs]


def test_decide_applies_gate_and_audit_notes():
    from policytrail.online.search import RetrievalEngine

    eng = RetrievalEngine.__new__(RetrievalEngine)
    eng.cfg = types.SimpleNamespace(retrieval=types.SimpleNamespace(
        lexical_count_weight=0.0, max_paragraphs_per_speech=2))
    eng.gate = eng.judge = None
    good, bad = _sp("p1", 5.0), _sp("p2", -9.0)
    for p in (good, bad):
        p.fused = p.score
    scan = SpeechScan("s", "Budget", 1, None, [good, bad], [], 2)
    res, _ = eng.decide(scan, "theme", Gate(0.0, -2.0))
    assert res.status == "mention" and [p.para_no for p in res.paragraphs] == [1]
    res, _ = eng.decide(SpeechScan("s", "B", 1, None, [bad], [], 1), "theme", Gate(0.0, -2.0))
    assert res.status == "no_mention" and res.confidence == "High" and len(res.closest) == 1
    with pytest.raises(ValueError):
        eng.decide(scan, "theme")


def test_borderline_judge_can_accept():
    from policytrail.online.search import RetrievalEngine

    eng = RetrievalEngine.__new__(RetrievalEngine)
    eng.cfg = types.SimpleNamespace(retrieval=types.SimpleNamespace(
        lexical_count_weight=0.0, max_paragraphs_per_speech=8))
    eng.gate = eng.judge = None
    mid = _sp("p3", -1.0)
    mid.fused = -1.0
    judge = types.SimpleNamespace(relevant=lambda theme, text: True)
    res, calls = eng.decide(SpeechScan("s", "B", 1, None, [mid], [], 1), "t", Gate(0.0, -2.0), judge)
    assert res.status == "mention" and res.confidence == "Low" and calls == 1
    no = types.SimpleNamespace(relevant=lambda theme, text: None)
    res, _ = eng.decide(SpeechScan("s", "B", 1, None, [mid], [], 1), "t", Gate(0.0, -2.0), no)
    assert res.status == "no_mention"


# ---------------------------------------------------------------- real data (skipped without an index)
def _index_ready():
    from policytrail.settings import DATA_DIR

    return (DATA_DIR / "indexes" / "ACTIVE").exists()


@pytest.mark.skipif(not _index_ready(), reason="no built index")
def test_real_engine_covers_every_speech_and_ai_row():
    from policytrail.online.factory import make_engine
    from policytrail.settings import DATA_DIR, load_settings

    cfg = load_settings()
    eng = make_engine(DATA_DIR, cfg, use_llm=False)
    try:
        res = eng.run(expand_theme("Artificial Intelligence", load_themes()))
    finally:
        eng.handle.close()
    assert [s.speech_id for s in res.speeches] == sorted(
        [s.speech_id for s in res.speeches], key=lambda i: next(x.order for x in res.speeches if x.speech_id == i))
    assert len(res.speeches) == 6
    status = {s.speech_id: s.status for s in res.speeches}
    assert status["2024-25"] == "no_mention" and status["2025-26"] == "mention"
    assert all(s.paragraphs or s.closest for s in res.speeches)


@pytest.mark.skipif(not _index_ready(), reason="no built index")
def test_cli_ask_modes(capsys):
    from policytrail.cli import main

    assert main(["ask"]) == 2
    assert main(["ask", "Tourism", "--no-llm"]) == 0
    out = capsys.readouterr().out
    assert "Searched all 6 speeches" in out and "[Budget" in out
    assert main(["ask", "Tourism", "--retrieval-only", "--no-llm"]) == 0
    assert "== Budget 2022-23" in capsys.readouterr().out


def test_write_thresholds_preserves_comments(tmp_path: Path):
    from policytrail.evaluation.runner import write_thresholds

    f = tmp_path / "c.yaml"
    f.write_text("retrieval:\n  relevance_threshold: null   # x\n  borderline_band: null\n", encoding="utf-8")
    write_thresholds(f, 1.5, (-0.5, 1.5))
    text = f.read_text(encoding="utf-8")
    assert "relevance_threshold: 1.50" in text and "borderline_band: [-0.50, 1.50]" in text
