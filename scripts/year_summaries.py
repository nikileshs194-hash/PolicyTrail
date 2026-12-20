"""Write a checked summary for each Budget speech: an overview plus cited major highlights.

    python scripts/year_summaries.py [--only 2025-26]

Output: data/cache/year_summaries.json (committed, so the host needs no AI call to show it).
It reads only data/processed/paragraphs.jsonl, so the server may stay running.

Every highlight is kept only if (a) its quote is an exact substring of the cited paragraph, (b) every number in
the statement appears in that paragraph, and (c) the statement has no judgement word. The overview is kept only
if it adds no number that is not in the highlights and has no judgement word.
"""
import argparse
import json
import re
import time
from collections import Counter

from policytrail.llm.groq_client import LLMUnavailable, make_client
from policytrail.online.generate import numbers, squash
from policytrail.online.guard import judgement_hits
from policytrail.settings import DATA_DIR, load_settings

OUT = DATA_DIR / "cache" / "year_summaries.json"
ANNOUNCE = re.compile(r"\b(I propose|I announce|is proposed|are proposed|will be (?:set up|launched|provided|"
                      r"introduced|exempted)|I am pleased to|has been allocated|I have provided|"
                      r"scheme|mission|programme|launch|allocat|outlay|exempt|reduc|increase|new )", re.IGNORECASE)
BATCH = 12
PER_SPEECH = 36
MAX_QUOTE_WORDS = 40

SYSTEM = (
    "You write neutral notes on an Indian Union Budget speech. You are given numbered paragraphs. "
    "Pick the paragraphs that state a concrete announcement, proposal, allocation, tax change or programme, "
    "and write one highlight for each. Rules: describe only what the paragraph says; never judge, rate or "
    "predict (no words such as good, bad, best, great, successful, effective, historic); use only numbers "
    "that appear in the paragraph; the quote must be copied word for word from that paragraph and be at "
    f"most {MAX_QUOTE_WORDS} words. Reply with JSON only: "
    '{"highlights":[{"para_no":12,"title":"3 to 7 word headline","statement":"one plain sentence, '
    'max 220 characters","quote":"exact words from the paragraph"}]}'
)


def tidy(t: str) -> str:
    return squash(t.replace("\u202f", " ").replace("\u00a0", " ").replace("\u2011", "-"))


def pick(paras: list[dict]) -> list[dict]:
    """Paragraphs most likely to hold announcements, spread across the speech's sections."""
    def score(p: dict) -> float:
        t = p["text"]
        money = len([a for a in (p.get("amounts") or []) if a.get("kind") == "money"])
        return min(money, 3) * 2 + len(ANNOUNCE.findall(t)) + min(len(t), 900) / 450

    ranked = sorted(paras, key=score, reverse=True)
    per_section: Counter = Counter()
    chosen: list[dict] = []
    for p in ranked:
        top = (p.get("section") or "").split(">")[0].strip()
        if per_section[top] >= 3:
            continue
        per_section[top] += 1
        chosen.append(p)
        if len(chosen) >= PER_SPEECH:
            break
    return sorted(chosen, key=lambda p: p["para_no"])


def parse_amounts(p: dict):
    a = p.get("amounts")
    if isinstance(a, str):
        try:
            a = json.loads(a.replace("'", '"'))
        except ValueError:
            a = []
    return a or []


FRAG = re.compile(r"\s*(?:\.{3}|\u2026)\s*")


def canon(t: str) -> str:
    return t.replace("\u2019", "'").replace("\u2018", "'").replace("\u201c", '"').replace("\u201d", '"') \
        .replace("\u2013", "-").replace("\u2014", "-")


def verbatim(quote: str, text: str) -> bool:
    """Every piece of the quote (split at "...") is word for word in the paragraph, in order."""
    pos, text = 0, canon(text)
    pieces = [f for f in FRAG.split(canon(quote)) if f.strip()]
    if not pieces or any(len(f.split()) < 3 for f in pieces):
        return False
    for f in pieces:
        i = text.find(f.strip(), pos)
        if i < 0:
            return False
        pos = i + len(f.strip())
    return True


def check(raw: dict, by_no: dict[int, dict]) -> tuple[dict | None, str]:
    no, quote, st, title = raw.get("para_no"), raw.get("quote"), raw.get("statement"), raw.get("title")
    if not isinstance(no, int) or no not in by_no:
        return None, "unknown paragraph"
    if not all(isinstance(x, str) and x.strip() for x in (quote, st, title)):
        return None, "missing field"
    text = tidy(by_no[no]["text"])
    quote, st, title = tidy(quote), tidy(st), tidy(title)
    if not verbatim(quote, text):
        return None, "quote not verbatim"
    quote = " … ".join(f for f in FRAG.split(quote) if f.strip())
    if len(quote.split()) > MAX_QUOTE_WORDS or len(st) > 240 or len(title) > 70:
        return None, "too long"
    if not numbers(st) <= numbers(text):
        return None, "number not in paragraph"
    if judgement_hits(st) or judgement_hits(title):
        return None, "judgement word"
    return {"para_no": no, "title": title, "statement": st, "quote": quote}, ""


def ask(client, user: str, tries: int = 6, salt: str = "") -> dict:
    for i in range(tries):
        try:
            return client.chat_json(SYSTEM if user.startswith("Paragraphs") else OVERVIEW_SYSTEM, user, salt=salt)
        except LLMUnavailable as e:
            wait = 20 + 15 * i
            print(f"   waiting {wait}s ({str(e)[:70]})", flush=True)
            time.sleep(wait)
    raise SystemExit("Groq stayed unavailable; run again later (finished speeches are kept).")


OVERVIEW_SYSTEM = (
    "You write a neutral two or three sentence overview of a Budget speech from the highlights given. "
    "Use only facts and numbers that appear in the highlights. Two sentences, at most 380 characters in all, so mention only the main themes. No judgement, rating or prediction. "
    'Reply with JSON only: {"overview":"..."}'
)

ap = argparse.ArgumentParser()
ap.add_argument("--only")
args = ap.parse_args()
cfg = load_settings()
client = make_client(cfg, DATA_DIR, role="generate")
if client is None:
    raise SystemExit("No Groq key or model configured (.env).")

with open(DATA_DIR / "processed" / "paragraphs.jsonl", encoding="utf-8") as fh:
    paras_all = [json.loads(x) for x in fh if x.strip()]
paras_all = [{**p, "para_no": int(p["para_no"]), "amounts": parse_amounts(p)} for p in paras_all]
speeches = sorted({p["speech_id"] for p in paras_all}, key=lambda s: next(int(p["order"]) for p in paras_all if p["speech_id"] == s))

out = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {"speeches": {}}
for sid in speeches:
    if args.only and sid != args.only:
        continue
    if sid in out["speeches"] and not args.only:
        print(sid, "already done")
        continue
    paras = [p for p in paras_all if p["speech_id"] == sid]
    by_no = {p["para_no"]: p for p in paras}
    cand = pick(paras)
    found: dict[int, dict] = {}
    dropped = 0
    reasons: Counter = Counter()
    for i in range(0, len(cand), BATCH):
        batch = cand[i:i + BATCH]
        body = "\n\n".join(f"Para {p['para_no']}: {squash(p['text'])[:750]}" for p in batch)
        data = ask(client, f"Paragraphs:\n\n{body}\n\nWrite 3 or 4 highlights from these paragraphs.")
        for raw in data.get("highlights", []):
            item, why = check(raw, by_no)
            if item and item["para_no"] not in found:
                found[item["para_no"]] = item
            else:
                dropped += 1
                reasons[why or "duplicate"] += 1
    highlights = [found[k] for k in sorted(found)]
    overview = None
    if highlights:
        lines = "\n".join(f"- {h['title']}: {h['statement']}" for h in highlights)
        allowed = set().union(*(numbers(h["statement"]) for h in highlights))
        hint = ""
        for attempt in range(3):
            o = ask(client, f"Highlights:\n{lines}\n\nWrite the overview.{hint}", salt=f"ov{attempt}").get("overview")
            if not isinstance(o, str):
                continue
            o = tidy(o)
            extra = numbers(o) - allowed
            if 20 < len(o) <= 600 and not extra and not judgement_hits(o):
                overview = o
                break
            hint = ("\n\nYour last overview was rejected: " + (f"it used numbers not in the highlights ({', '.join(sorted(extra))}); " if extra else "")
                    + ("it was too long; " if len(o) > 600 else "") + "Use fewer numbers, two short sentences, no judgement.")
    out["speeches"][sid] = {"overview": overview, "highlights": highlights,
                            "model": client.model, "dropped": dropped,
                            "dropped_reasons": dict(reasons)}
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{sid}: {len(highlights)} highlights kept, {dropped} dropped, overview={'yes' if overview else 'no'} {dict(reasons)}", flush=True)
