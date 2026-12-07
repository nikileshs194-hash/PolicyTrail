"""Layers 2 and 3 on generated statements.

Layer 2 - word filter (deterministic): a statement containing a judgement word or pattern *outside
marked quotes* is removed. Quotes are never filtered: they are the speech's own words.
Layer 3 - claim + neutrality check: ONE call per speech to the independent checker model
(``models.llm_check``, a different family from the generator) comparing all of that speech's
statements with their paragraphs; unsupported or evaluative statements are removed.

A removed statement is never silently lost: it is written to the audit log with the reason, and the
paragraph stays visible as a plain quote (extractive item), so the evidence is not hidden either.
"""

from __future__ import annotations

from ..llm.groq_client import GroqClient, LLMUnavailable
from ..llm.prompts import get_prompt
from .guard import judgement_hits, strip_quotes


def _flag_for_check(statements: list[tuple[int, str, str]]) -> str:
    return "\n".join(
        f'<statement index="{i}">{s.replace("<", "(").replace(">", ")")}</statement>\n'
        f'<paragraph index="{i}">{p.replace("<", "(").replace(">", ")")}</paragraph>'
        for i, s, p in statements)


class Verifier:
    def __init__(self, check_client: GroqClient | None, audit=None):
        self.client, self.audit = check_client, audit

    def _remove(self, speech: dict, item: dict, layer: str, rule: str, reason: str, theme: str) -> None:
        speech.setdefault("removed", []).append(
            {"para_no": item["para_no"], "text": item["statement"], "reason": f"{layer}: {reason}"})
        if self.audit is not None:
            self.audit.log(layer=layer, rule=rule, theme=theme, removed=item["statement"],
                           reason=reason, model=getattr(self.client, "model", None)
                           if layer == "L3-claim" else None)
        # the evidence stays: degrade to the verbatim quote
        item["statement"] = f"“{item['quote']}”"
        item["source"] = "extractive"

    def word_filter(self, theme: str, speeches: list[dict]) -> int:
        removed = 0
        for s in speeches:
            for it in s["items"]:
                if it["source"] != "llm":
                    continue
                hits = judgement_hits(strip_quotes(it["statement"]))
                if hits:
                    self._remove(s, it, "L2-words", hits[0], f"judgement wording: {', '.join(hits[:3])}",
                                 theme)
                    removed += 1
        return removed

    def claim_check(self, theme: str, speeches: list[dict], by_key: dict) -> int:
        """Returns the number of LLM calls made."""
        if self.client is None:
            return 0
        calls = 0
        prompt = get_prompt("check")
        for s in speeches:
            llm_items = [it for it in s["items"] if it["source"] == "llm"]
            if not llm_items:
                continue
            numbered = [(i, it["statement"], by_key[(s["speech_id"], it["para_no"])]["text"])
                        for i, it in enumerate(llm_items)]
            try:
                calls += 1
                data = self.client.chat_json(prompt.text, _flag_for_check(numbered), salt=prompt.version)
            except LLMUnavailable:
                if self.audit is not None:
                    self.audit.log("L3-claim", "checker unavailable", theme, "", "claim check skipped; "
                                   "statements kept after deterministic checks only")
                continue
            verdicts = {r.get("index"): r for r in data.get("results", []) if isinstance(r, dict)}
            for i, it in enumerate(llm_items):
                v = verdicts.get(i)
                if v is None or v.get("supported") is not True:
                    self._remove(s, it, "L3-claim", "unsupported", "claim not supported by its paragraph",
                                 theme)
                elif v.get("neutral") is not True:
                    self._remove(s, it, "L3-claim", "not neutral", "statement is evaluative", theme)
        return calls

    def apply(self, theme: str, speeches: list[dict], by_key: dict) -> int:
        self.word_filter(theme, speeches)
        return self.claim_check(theme, speeches, by_key)
