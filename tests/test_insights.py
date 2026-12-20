"""Scheme map, year summaries: plain counting, no models."""

from __future__ import annotations

import json

from policytrail.ingest.schemes import SchemeGraph
from policytrail.online import insights

ORDER = ["a", "b", "c"]


def _p(speech: str, n: int, text: str) -> dict:
    return {"speech_id": speech, "para_no": n, "text": text, "order": ORDER.index(speech)}


def test_scheme_graph_lists_speeches_oldest_first_and_sorts_widest_first():
    g = SchemeGraph(order={"a": 0, "b": 1, "c": 2})
    g.mentions["Wide"] = {"c": [4], "a": [1, 2]}
    g.mentions["Narrow"] = {"b": [7]}
    rows = insights.scheme_graph(g, ORDER)
    assert [r["scheme"] for r in rows] == ["Wide", "Narrow"]
    assert rows[0]["speeches"] == ["a", "c"] and rows[0]["first_in"] == "a"
    assert rows[0]["paragraphs"] == {"a": [1, 2], "c": [4]} and rows[0]["total"] == 3


def test_year_facts_outline_new_schemes_figures_and_neighbours():
    ps = [
        {"speech_id": "a", "para_no": 1, "label": "Budget A", "date": "2022-02-01", "section": "Roads > Highways",
         "text": "Spend of ₹ 5 crore on roads.", "amounts": [{"text": "₹ 5 crore", "kind": "money"}]},
        {"speech_id": "a", "para_no": 2, "label": "Budget A", "date": "2022-02-01", "section": "Roads > Rural",
         "text": "More roads. A total of ₹ 2 lakh crore is set aside.",
         "amounts": [{"text": "₹ 2 lakh crore", "kind": "money"}, {"text": "5 per cent", "kind": "percent"}]},
        {"speech_id": "a", "para_no": 3, "label": "Budget A", "date": "2022-02-01", "section": "Tax",
         "text": "Tax change.", "amounts": []},
        {"speech_id": "b", "para_no": 1, "label": "Budget B", "date": "2023-02-01", "section": "Tax",
         "text": "Scheme X is back.", "amounts": []},
    ]
    g = SchemeGraph(order={"a": 0, "b": 1})
    g.mentions["Scheme X"] = {"a": [1], "b": [1]}
    g.mentions["Scheme Y"] = {"b": [1]}
    amounts_of = lambda p: p["amounts"]
    atlas = {"themes": [{"theme": "Roads", "cells": {"a": {"status": "mention", "paragraphs": 2},
                                                       "b": {"status": "no_mention", "paragraphs": 0}}}]}
    a = insights.year_facts("a", ps, g, ["a", "b"], atlas, amounts_of)
    assert a["paragraphs"] == 3 and a["is_first"] and a["prev"] is None and a["next"] == "b"
    assert a["outline"][0] == {"section": "Roads", "paragraphs": 2, "first_para": 1}
    assert a["top_figures"][0]["amount"] == "₹ 2 lakh crore" and a["top_figures"][0]["para_no"] == 2
    assert a["top_themes"] == [{"theme": "Roads", "paragraphs": 2}]
    b = insights.year_facts("b", ps, g, ["a", "b"], atlas, amounts_of)
    assert b["new_schemes"] == ["Scheme Y"] and b["prev"] == "a" and b["top_themes"] == []
    assert insights.year_facts("zzz", ps, g, ["a", "b"], atlas, amounts_of) is None


def test_saved_year_highlights_are_word_for_word_in_their_paragraph():
    """Guardrail on the committed summaries: every quote exists in the cited paragraph, numbers too, and
    no judgement word is in the AI-written text."""
    import re

    from policytrail.online.generate import numbers
    from policytrail.online.guard import judgement_hits
    from policytrail.settings import DATA_DIR

    f = DATA_DIR / "cache" / "year_summaries.json"
    pf = DATA_DIR / "processed" / "paragraphs.jsonl"
    if not f.exists() or not pf.exists():
        import pytest
        pytest.skip("no saved year summaries")
    text = {}
    for line in pf.read_text(encoding="utf-8").splitlines():
        if line.strip():
            p = json.loads(line)
            text[(p["speech_id"], int(p["para_no"]))] = " ".join(p["text"].replace("\u202f", " ").replace("\u00a0", " ").split())
    canon = lambda t: t.replace("\u2019", "'").replace("\u2018", "'").replace("\u201c", '"').replace("\u201d", '"').replace("\u2013", "-").replace("\u2014", "-")
    saved = json.loads(f.read_text(encoding="utf-8"))["speeches"]
    assert len(saved) == 6
    for sid, s in saved.items():
        assert s["highlights"], sid
        for h in s["highlights"]:
            para = canon(text[(sid, h["para_no"])])
            pos = 0
            for piece in [x for x in re.split(r"\s*(?:\.{3}|\u2026)\s*", canon(h["quote"])) if x.strip()]:
                i = para.find(piece.strip(), pos)
                assert i >= 0, (sid, h["para_no"], piece)
                pos = i + len(piece.strip())
            assert numbers(h["statement"]) <= numbers(para), (sid, h["para_no"])
            assert not judgement_hits(h["statement"]) and not judgement_hits(h["title"]), (sid, h["para_no"])
        if s["overview"]:
            allowed = set().union(*(numbers(h["statement"]) for h in s["highlights"]))
            assert numbers(s["overview"]) <= allowed and not judgement_hits(s["overview"]), sid
