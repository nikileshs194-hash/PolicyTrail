"""Ask about a topic; see what India's six speeches and each other country's budget documents say about it.

India's side is the app's normal timeline (guardrails, paragraph citations). The other countries are searched
in ``data/compare/corpus/<country>.jsonl`` (verbatim paragraphs from official documents, each with a source
URL). A paragraph counts as a mention only if it contains the topic or one of its listed synonyms as whole
words; otherwise that country-year says "No mention". Nothing is summarised or rated here, and a missing
mention means "not found in the documents we hold", never "this government does nothing on it".
"""

from __future__ import annotations

import json
import math
import os
import re
import time
import unicodedata
from dataclasses import dataclass
from pathlib import Path

from ..settings import DATA_DIR

COUNTRIES = ["United States", "China", "Germany", "Japan"]
FILES = {"United States": "usa.jsonl", "China": "china.jsonl", "Germany": "germany.jsonl", "Japan": "japan.jsonl"}
PER_YEAR = 2
COVERAGE = {
    "India": "All six Union Budget speeches, searched paragraph by paragraph.",
    "United States": "The President's Budget volumes for FY2022 to FY2025 and the FY2026 budget letter and mid-session review. The FY2026 text is limited.",
    "China": "The Government Work Report and the Ministry of Finance budget report for each year, 2022 to 2026.",
    "Germany": "Bundestag reports on each year's budget law only. It does not include the ministry budget documents, so topics may be missed: a 'no mention' here is weak evidence. Texts are German; English renderings are our own and unofficial.",
    "Japan": "The Ministry of Finance 'Highlights of the Draft Budget' and the Public Finance Fact Sheet, FY2022 to FY2026.",
}
MAX_QUOTE_CHARS = 700

DISCLAIMER = ("This compares what each country's own budget documents say about the topic you asked about. It does "
              "not rate any government, say whose budget is better, or say what India should do. Other countries' "
              "figures use their own fiscal years and definitions. 'No mention' means the topic was not found in the "
              "documents we hold for that country, not that nothing is done about it.")


@dataclass
class Para:
    country: str
    year: str
    doc: str
    url: str
    loc: str
    text: str
    text_en: str | None
    low: str


def _pattern(term: str) -> re.Pattern:
    flags = 0 if (term.isupper() and len(term) <= 5) else re.IGNORECASE
    body = r"[\s\-]?".join(re.escape(w) for w in term.split())  # "cyber security" also matches cybersecurity
    return re.compile(r"(?<![A-Za-z0-9])" + body + r"(?![A-Za-z0-9])", flags)


class PeerCorpus:
    def __init__(self, directory: Path):
        self.paras: dict[str, list[Para]] = {c: [] for c in COUNTRIES}
        for country, fn in FILES.items():
            f = directory / fn
            if not f.exists():
                continue
            for line in f.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                r = json.loads(line)
                if not r.get("text") or "\ufffd" in r["text"] or not str(r.get("url", "")).startswith("http"):
                    continue
                text_en = r.get("text_en")
                self.paras[country].append(Para(
                    country, str(r["year"]), r.get("doc", ""), r["url"], r.get("loc", ""), r["text"], text_en,
                    ""))

    def years(self, country: str) -> list[str]:
        return sorted({p.year for p in self.paras[country]})

    def search(self, country: str, terms: list[str]) -> dict[str, list[dict]]:
        pats = [(t, _pattern(t), 2.0 if i == 0 else 1.0) for i, t in enumerate(terms) if t.strip()]
        out: dict[str, list[tuple[float, Para, list[str]]]] = {y: [] for y in self.years(country)}
        for p in self.paras[country]:
            hay = p.text if not p.text_en else f"{p.text} {p.text_en}"
            hit = [(t, w, len(pt.findall(hay))) for t, pt, w in pats]
            hit = [h for h in hit if h[2]]
            if not hit:
                continue
            score = sum(w * (1 + math.log(n)) for _, w, n in hit)
            out[p.year].append((score, p, [t for t, _, _ in hit]))
        pat_by = {t: pt for t, pt, _ in pats}
        return {y: [self._item(p, m, pat_by) for _, p, m in sorted(v, key=lambda x: -x[0])[:PER_YEAR]]
                for y, v in out.items()}

    @staticmethod
    def _excerpt(text: str, pats: list[re.Pattern]) -> str:
        """The sentence that names the topic (plus the next if short), so readers see the point, not a page."""
        sents = re.split(r"(?<=[.!?])\s+", text)
        for i, sent in enumerate(sents):
            if any(pt.search(sent) for pt in pats):
                out = sent
                if len(out) < 140 and i + 1 < len(sents):
                    out += " " + sents[i + 1]
                return out if len(out) <= 360 else out[:360].rsplit(" ", 1)[0] + " …"
        return text[:360]

    @staticmethod
    def _item(p: Para, matched: list[str], pat_by: dict) -> dict:
        text = p.text if len(p.text) <= MAX_QUOTE_CHARS else p.text[:MAX_QUOTE_CHARS].rsplit(" ", 1)[0] + " …"
        ex = PeerCorpus._excerpt(p.text, [pat_by[t] for t in matched if t in pat_by])
        return {"quote": text, "excerpt": ex, "translation": p.text_en, "doc": p.doc, "loc": p.loc, "url": p.url,
                "matched": matched[:4]}


_QSTOP = {"a", "an", "the", "and", "or", "of", "in", "on", "for", "to", "is", "are", "what", "which", "who", "how", "do", "does",
          "say", "says", "about", "budget", "budgets", "compare", "comparison", "country", "countries", "tell", "me", "show"}
_FILLER = {"spending", "policy", "policies", "budget", "allocation", "allocations", "funding", "expenditure",
           "measures", "schemes", "scheme", "sector", "initiatives", "plans", "plan", "in", "on", "for", "of"}
_SPELL = [("defence", "defense"), ("programme", "program"), ("labour", "labor"), ("centre", "center"),
          ("organisation", "organization"), ("licence", "license"), ("favour", "favor")]


def peer_terms(typed: str, curated: list[str]) -> list[str]:
    """Terms used to search other countries: the topic as typed, curated synonyms, US/UK spellings.

    The AI-suggested related terms used for India's speeches are deliberately NOT used here: they widen a
    topic ("cyber security" -> "data protection") and would make unrelated paragraphs look like mentions.
    """
    out: list[str] = []
    core = " ".join(w for w in typed.split() if w.lower() not in _FILLER)
    extra = [core] if core and core.lower() != typed.lower() else []
    for t in [typed] + extra + curated:
        for v in (t, *[t.lower().replace(a, b) for a, b in _SPELL if a in t.lower()],
                  *[t.lower().replace(b, a) for a, b in _SPELL if b in t.lower()]):
            if v and v.lower() not in {x.lower() for x in out}:
                out.append(v)
    return out


def _plural(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


class CompareService:
    def __init__(self, service, corpus_dir: Path | None = None):
        self.service = service
        self.corpus = PeerCorpus(corpus_dir or DATA_DIR / "compare" / "corpus")
        self._cache: dict[tuple, tuple[float, dict]] = {}
        self._ttl = float(os.environ.get("POLICYTRAIL_CACHE_TTL_S", "1800"))

    @staticmethod
    def _key(question: str, mode: str) -> tuple:
        return (re.sub(r"\s+", " ", (question or "").strip().lower()), mode)

    def is_cached(self, question: str, mode: str = "auto") -> bool:
        hit = self._cache.get(self._key(question, mode))
        return bool(hit and time.monotonic() - hit[0] < self._ttl)

    def answer(self, question: str, mode: str = "auto") -> dict:
        key = self._key(question, mode)
        hit = self._cache.get(key)
        if hit and time.monotonic() - hit[0] < self._ttl:
            return hit[1]
        out = self._answer(question, mode)
        if out.get("status") in ("ok", "no_match"):
            if len(self._cache) > 200:
                self._cache.pop(next(iter(self._cache)))
            self._cache[key] = (time.monotonic(), out)
        return out

    @staticmethod
    def _clean(question: str) -> str:
        """Drop comparison phrasing and accents so "Compare défense across countries" searches "defense"."""
        q = unicodedata.normalize("NFKD", question)
        q = "".join(ch for ch in q if not unicodedata.combining(ch))
        q = re.sub(r"\b(compare|comparison|compared|across|between|among|versus|vs)\b\.?", " ", q, flags=re.I)
        q = re.sub(r"\b(india|indian)\s+(and|with|to)\s+(other|the other)?\s*(countries|nations|budgets)?\b", " ", q, flags=re.I)
        q = re.sub(r"\b(all|the|other|these|four|five|major|biggest|largest)?\s*(countries|nations|budgets|economies)\b", " ", q, flags=re.I)
        if re.match(r"\s*(what|which|how|where|who|does|do|is|are|tell me|show me|explain)\b", q, re.I):
            m = re.search(r"\b(?:about|for|on|regarding|towards?)\s+(.+)$", q, re.I)
            if m:
                q = m.group(1)
        q = re.sub(r"\b(in|for|of|on|with)\s*$", " ", re.sub(r"\s+", " ", q).strip(), flags=re.I)
        return re.sub(r"\s+", " ", q).strip(" ?.,") or question

    def _answer(self, question: str, mode: str) -> dict:
        question = re.sub(r"\s+", " ", (question or "").strip())
        words = [w for w in re.findall(r"[A-Za-z0-9\u0900-\u097F]+", question.lower()) if w not in _QSTOP]
        if len(question) < 2 or not any(len(w) >= 2 for w in words):
            return {"status": "need_topic", "query": question, "countries": [],
                    "message": "Type a topic or a question, for example “cyber security” or “What do the budgets say about nuclear energy?”"}
        guard = getattr(self.service, "guard", None)
        asked = question
        if guard is None or guard.check(question).label == "ok":
            asked = self._clean(question)
            from ..online.expand import lookup

            if lookup(self.service.themes, asked) is None:
                parts = [x.strip() for x in re.split(r"\s+(?:and|vs\.?|versus|&)\s+|\s*,\s*", asked, flags=re.I) if len(x.strip()) > 1]
                if len(parts) > 1:
                    return {"status": "several_topics", "query": question, "countries": [], "suggestions": parts[:4],
                            "message": "That names more than one topic. Compare one topic at a time so each answer stays clear."}
        base = self.service.answer(asked, mode)
        if base["status"] == "refused_with_timeline":
            return {"status": "refused", "message": base.get("message", ""), "label": base.get("label"),
                    "query": question, "countries": []}
        if base["status"] not in ("ok", "refused_with_timeline") or not base.get("timelines"):
            return {"status": base["status"], "message": base.get("message", ""), "label": base.get("label"),
                    "query": question, "countries": []}
        tl = base["timelines"][0]
        theme = tl["canonical_theme"]
        from ..online.expand import lookup

        entry = lookup(self.service.themes, tl["theme"])  # curated aliases only: no AI terms, no loose single words
        terms = peer_terms(tl["theme"], ([entry.name] + entry.aliases) if entry else [])
        india = {
            "country": "India", "unit": "speech",
            "periods": [{"period": s["label"], "speech_id": s["speech_id"],
                         "status": s["status"],
                         "items": [{"quote": i["quote"], "statement": i.get("statement"), "citation": i["citation"],
                                    "para_no": i["para_no"], "source": i.get("source")} for i in s["items"][:PER_YEAR]]}
                        for s in tl["speeches"]],
        }
        countries = [india]
        for c in COUNTRIES:
            if not self.corpus.paras[c]:
                countries.append({"country": c, "unit": "year", "periods": [], "missing": True})
                continue
            found = self.corpus.search(c, terms)
            countries.append({"country": c, "unit": "year", "periods": [
                {"period": y, "status": "mention" if items else "no_mention", "items": items}
                for y, items in found.items()]})
        for c in countries:
            hits = [p["period"] for p in c["periods"] if p["status"] == "mention"]
            c["with_mention"] = len(hits)
            c["total"] = len(c["periods"])
            c["first"] = hits[0] if hits else None
            c["last"] = hits[-1] if hits else None
            c["coverage"] = COVERAGE[c["country"]]
        out = {"status": "ok", "query": question, "theme": theme, "expanded_terms": terms[:12],
               "countries": countries, "comparison": self._lines(theme, countries),
               "summary": self._summary(theme, countries), "disclaimer": DISCLAIMER}
        themes = (base.get("plan") or {}).get("themes") or []
        if len(themes) > 1:
            out["note"] = (f"You named more than one topic. This comparison covers “{theme}”. "
                           "Ask for the others separately to compare them the same way.")
        if base["status"] == "refused_with_timeline":
            out["status"] = "refused_with_timeline"
            out["label"] = base.get("label")
            out["message"] = base.get("message")
        if all(c["with_mention"] == 0 for c in countries):
            out["status"] = "no_match"
            out["message"] = (f"“{theme}” was not found in any of the budgets we hold: India's six speeches or the "
                              "other four countries' documents. Try another word for the same topic.")
        return out

    @staticmethod
    def _summary(theme: str, countries: list[dict]) -> str:
        have = [c for c in countries if not c.get("missing")]
        yes = [c["country"] for c in have if c["with_mention"]]
        no = [c["country"] for c in have if not c["with_mention"]]
        most = sorted((c for c in have if c["with_mention"]), key=lambda c: -c["with_mention"] / max(c["total"], 1))
        s = f"Of the {len(have)} budgets compared, {len(yes)} mention “{theme}”"
        s += (f": {', '.join(yes)}." if yes else ".")
        if no:
            s += f" Not found for {', '.join(no)} in the documents we hold."
        if most:
            m = most[0]
            s += (f" It appears most consistently in {m['country']} ({m['with_mention']} of {m['total']} "
                  f"{'speeches' if m['unit'] == 'speech' else 'budget years'}).")
        return s

    @staticmethod
    def _lines(theme: str, countries: list[dict]) -> list[str]:
        lines = []
        for c in countries:
            if c.get("missing"):
                lines.append(f"{c['country']}: no documents loaded yet.")
                continue
            n, t = c["with_mention"], c["total"]
            unit = "speeches" if c["unit"] == "speech" else "budget years"
            if n == 0:
                lines.append(f"{c['country']}: no mention of “{theme}” in any of the {t} {unit} we hold.")
            else:
                yrs = ", ".join(p["period"] for p in c["periods"] if p["status"] == "mention")
                lines.append(f"{c['country']}: mentioned in {n} of {t} {unit} ({yrs}).")
        return lines
