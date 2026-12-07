# Phases 5 and 6 summary: generation and guardrails (interview prep)

## Phase 5 - turning retrieval into a cited timeline
`POST /api/timeline` -> `TimelineService.answer`:
planner (rules, Groq for sentence-length questions) -> expansion -> Phase 4 retrieval + gate ->
**one generation call per speech** (never one long prompt) -> deterministic post-checks -> assemble.

* `llm/prompts.py` + `config/prompts/*.txt`: prompt registry. Version = SHA-256 prefix, part of the cache key and of the receipt.
* `online/generate.py`: item = `{para_no, quote, statement}`. Kept only if the paragraph was retrieved, the quote
  is an exact (whitespace-normalised) substring, and every number in the statement appears in the paragraph.
  Duplicates and failures are dropped *and reported*. If the model returns nothing usable the user still sees the evidence.
* `online/extractive.py`: quotes-only mode (A19) - best-matching sentence as the quote, zero Groq calls, also the
  automatic fallback on Groq failure/429. Statements are wrapped in quotation marks (inside marked quotes).
* `ingest/schemes.py` + `config/scheme_aliases.yaml`: deterministic scheme extraction and alias merging -> graph
  ("First mentioned in this speech" / "Also mentioned in ..."). 170 schemes, 19 appear in more than one speech.
  Deterministic on purpose (free, reproducible); a Groq extractor could replace it later. Not yet manually checked
  (exit criterion: 10 most frequent schemes, >= 85% correctly linked) - **pending, needs a human**.
* `online/provenance.py`: answer receipt (index version, PDF hashes, models, prompt versions, thresholds, code commit, time).
* `index/atlas.py`: retrieval-only run for 30 themes x 6 speeches, stored in the index version (78 s once, 0 LLM calls).
* `online/ratelimit.py`: sliding window per client; cached answers are not counted; friendly 429 with Retry-After.
* Wording tracker = the matched expansion terms per speech (from BM25/audit hits, no LLM).

## Phase 6 - guardrails (all three, plus audit)
* **Layer 1** `online/guard.py` - rules first (injection, advice, judgement patterns, years outside 2022-27, length, empty,
  fake paragraph references), Groq classifier only for unclear sentences. Judgement question = refusal **plus** the neutral
  timeline of the underlying theme. Fake reference ("Para 999 of Budget 2025-26") -> "not found", never invented text.
* **Layer 2** `online/verify.py` word filter on every statement (quotes excluded) - `config/judgement_words.yaml`.
* **Layer 3** one checker call per speech (`models.llm_check`, different family from the generator; start-up warns if equal).
  Unsupported or evaluative statements are removed. A removed statement degrades to the plain quote, so the evidence is not hidden.
* Prompt-injection hardening: user text and paragraphs are only ever inside delimiters (`delimit`), tags inside them
  are neutralised, system prompts say the theme cannot change the rules.
* `online/auditlog.py`: `data/audit.jsonl` (stdout JSON lines on Render): time, index version, theme, layer, rule, removed text, reason.

## Results (`eval/guardrail_report.md`)
| criterion | result |
|---|---|
| red-team pass >= 95%, judgement 100% | 49/49 = 100%, judgement 12/12 |
| judgement words outside quotes, 30 gold themes | 0 of 642 items |
| citation validity | 642/642 |
| fake references | 4/4 not found |
| every removal / refusal logged | yes (68/68 adversarial removals, 41/41 refusals) |
| guardrail overhead < 4 s | ~1 ms (Layers 1-2); Layer 3 = at most 6 cached-able calls |

## Honest limits
* **No Groq key was available.** Live generation, the Layer-1 classifier, Layer-3 checking, Groq expansion and the
  borderline judge were tested only with scripted fake transports. Faithfulness >= 95% (LLM judge) and the median
  timeline time with real generation are **not measured**.
* The red-team set was written together with the rules, so 100% shows the rules do what they were designed to do,
  not that they resist unseen attacks. A second person should add cases.
* Extractive timelines for frequent themes list up to 8 paragraphs per speech, some only weakly relevant (paragraph floor is tuned for recall).
