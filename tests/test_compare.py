"""The India-vs-peers comparison data: every peer fact carries a source, no judgement words, India is included."""

import json

import pytest

from policytrail.online.guard import judgement_hits
from policytrail.settings import DATA_DIR

F = DATA_DIR / "compare" / "compare.json"
pytestmark = pytest.mark.skipif(not F.exists(), reason="comparison data not built")


def _doc():
    return json.loads(F.read_text(encoding="utf-8"))


def test_five_countries_and_years():
    cs = _doc()["fiscal"]["countries"]
    assert set(cs) == {"India", "United States", "China", "Germany", "Japan"}
    for c in cs.values():
        for k in ("revenue", "expenditure", "balance", "debt", "gdp_usd_bn"):
            assert all(str(y) in c[k] for y in range(2020, 2025)), k


def test_every_peer_statement_has_a_source_and_no_judgement():
    peers = _doc()["peers"]
    assert all(peers[c] for c in ("United States", "China", "Germany", "Japan"))
    for c, p in peers.items():
        assert len(p["years"]) == 5
        for y in p["years"].values():
            for pr in y["priorities"]:
                assert pr["url"].startswith("http"), (c, pr)
                assert not judgement_hits(pr["statement"]), (c, pr["statement"])


def test_india_quotes_cite_a_paragraph():
    for theme, speeches in _doc()["india"].items():
        assert len(speeches) == 6
        for s in speeches:
            assert all(i["citation"] and i["quote"] for i in s["items"]), theme


# ---- query-driven comparison ------------------------------------------------------------------
from policytrail.compare.service import CompareService, PeerCorpus  # noqa: E402


def _corpus(tmp_path):
    rows = [
        {"country": "China", "year": "2023", "doc": "Work Report", "url": "https://example.org/c", "loc": "s1",
         "text": "We will strengthen cybersecurity and data security across key sectors of the economy."},
        {"country": "China", "year": "2024", "doc": "Work Report", "url": "https://example.org/c", "loc": "s2",
         "text": "We will expand rural roads and improve irrigation for farmers in poor regions."},
        {"country": "Japan", "year": "FY2023", "doc": "Highlights", "url": "https://example.org/j", "loc": "p3",
         "text": "Spending on defence will rise, and Japan will build up its counterstrike capability."},
    ]
    for c, fn in (("China", "china.jsonl"), ("Japan", "japan.jsonl")):
        (tmp_path / fn).write_text("\n".join(json.dumps(r) for r in rows if r["country"] == c), encoding="utf-8")
    return tmp_path


def test_peer_search_matches_joined_spelling_and_reports_no_mention(tmp_path):
    corpus = PeerCorpus(_corpus(tmp_path))
    hits = corpus.search("China", ["cyber security"])
    assert len(hits["2023"]) == 1 and hits["2024"] == []
    assert corpus.search("Japan", ["cyber security"])["FY2023"] == []
    assert corpus.search("Japan", ["defence"])["FY2023"][0]["url"].startswith("https://")


class _FakeService:
    themes: dict = {}

    def __init__(self, status="ok", theme="cyber security"):
        self.status, self.theme = status, theme

    def answer(self, q, mode="auto"):
        if self.status != "ok":
            return {"status": self.status, "message": "no", "timelines": []}
        speeches = [{"speech_id": "2022-23", "label": "Budget 2022-23", "status": "no_mention", "items": []}]
        return {"status": "ok", "timelines": [{"canonical_theme": self.theme, "theme": self.theme,
                                               "expanded_terms": [self.theme], "speeches": speeches}]}


def test_compare_answer_says_no_mention_and_no_match(tmp_path):
    svc = CompareService(_FakeService(), _corpus(tmp_path))
    out = svc.answer("cyber security")
    assert out["status"] == "ok"
    by = {c["country"]: c for c in out["countries"]}
    assert by["India"]["with_mention"] == 0 and by["China"]["with_mention"] == 1
    assert any("India: no mention" in line for line in out["comparison"])
    none = CompareService(_FakeService(theme="quantum bananas"), _corpus(tmp_path)).answer("quantum bananas")
    assert none["status"] == "no_match"


def test_refused_question_is_passed_through(tmp_path):
    out = CompareService(_FakeService("refused"), _corpus(tmp_path)).answer("which budget is best")
    assert out["status"] == "refused" and out["countries"] == []


def test_peer_terms_use_typed_topic_and_spellings_only():
    from policytrail.compare.service import peer_terms

    t = peer_terms("Defence", ["armed forces"])
    assert t[0] == "Defence" and "defense" in t and "armed forces" in t
    assert "data protection" not in peer_terms("cyber security", [])


def test_filler_words_are_stripped_for_peers():
    from policytrail.compare.service import peer_terms

    t = peer_terms("defence spending", [])
    assert "defence" in t and "defense" in t


def test_question_cleaning_and_multi_topic(tmp_path):
    assert CompareService._clean("Compare défense across countries") == "defense"
    assert CompareService._clean("What do the budgets say about cyber security?").lower().endswith("cyber security")
    svc = CompareService(_FakeService(), _corpus(tmp_path))
    out = svc.answer("cyber security and agriculture")
    assert out["status"] == "several_topics" and out["suggestions"] == ["cyber security", "agriculture"]
    assert svc.answer("")["status"] == "need_topic" and svc.answer("[a-z]+")["status"] == "need_topic"


def test_natural_questions_reduce_to_the_topic():
    assert CompareService._clean("What does each country budget for healthcare?") == "healthcare"
    assert CompareService._clean("AI and agriculture") == "AI and agriculture"
