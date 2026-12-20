"""Scheme map and the feedback log: plain counting, no models."""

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


def test_feedback_is_appended_as_json_lines_and_trimmed(tmp_path):
    f = tmp_path / "x" / "feedback.jsonl"
    e = insights.feedback_entry("q" * 500, "Rail", True, "n" * 900, "v1")
    insights.save_feedback(f, e)
    insights.save_feedback(f, insights.feedback_entry("second", None, False, "", "v1"))
    lines = [json.loads(x) for x in f.read_text(encoding="utf-8").splitlines()]
    assert len(lines) == 2 and len(lines[0]["question"]) == 200 and len(lines[0]["note"]) == 300
    assert lines[1]["helpful"] is False and lines[1]["theme"] == ""
