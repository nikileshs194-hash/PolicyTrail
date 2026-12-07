# Phase 2 — Chunking: what was built and how to explain it

**Done 8 December 2026.** Maps to *implementation.md* Phase 2, *architecture.md* §5 (stages 3–4: segment, enrich) and §5.1 (structural checks).

## 1. In one minute

> Phase 2 turns each cleaned speech into **numbered paragraphs, one paragraph = one chunk**, because the paragraph number printed in the speech is the unit every citation will point to. A state-machine segmenter skips the cover and contents, starts a paragraph only where the bold number is the *next expected number*, tracks Part A / Part B and section headings, keeps list items inside their paragraph and stops at the annexures. Each paragraph then gets a contextual text for embedding, neighbour links, a content hash and the amounts it mentions. Structural checks decide whether a speech is published: **all six pass, and the paragraph counts equal the last number printed in each PDF (157 / 155 / 97 / 165 / 161 / 177).**

## 2. What exists now

| Piece | File | Job |
|---|---|---|
| Segmenter | `ingest/segment.py` | Lines → paragraphs with part, section, pages; list-item immunity; annexure cut-off |
| Checks | `ingest/checks.py` | Numbering continuous, count equals the expected last number (±2), no empty paragraphs, Part A first, parts in order |
| Amounts | `ingest/amounts.py` | `₹ / Rs` amounts, counts such as "1 crore farmers", percentages — verbatim, with offsets |
| Builder + driver | `ingest/paragraphs.py` | Records, `context_text`, `prev_id`/`next_id`, `text_hash`; writes `paragraphs.jsonl` atomically and `ingest_report.md` |
| CLI | `cli.py` | `policytrail ingest` = Phase 1 clean, then Phase 2; exit code 1 if a speech fails its checks |
| Config | `config/policytrail.yaml` | `ingestion.expected_paragraphs`, `expected_tolerance`, `max_para_gap_warning` |

## 3. Results (measured)

| Speech | Paragraphs | Last no. | Cross a page | Headings | Amounts | Lines skipped before body | Annexure lines dropped |
|---|---:|---:|---:|---:|---:|---:|---:|
| 2022-23 | 157 | 157 | 14 | 76 | 77 | 59 | 107 |
| 2023-24 | 155 | 155 | 14 | 113 | 149 | 56 | 671 |
| Interim 2024-25 | 97 | 97 | 19 | 43 | 55 | 35 | 0 |
| 2024-25 | 165 | 165 | 11 | 108 | 109 | 38 | 867 |
| 2025-26 | 161 | 161 | 8 | 112 | 128 | 34 | 910 |
| 2026-27 | 177 | 177 | 10 | 58 | 54 | 34 | 931 |

Total **912 paragraphs**, 0 check errors, 0 warnings, no paragraph over 3,000 characters (a swallowed table would be huge). Tests: **160 pass**, ruff clean, 91% coverage.

## 4. Design decisions you should be able to defend

1. **Paragraph = chunk.** The speech itself numbers its paragraphs, so a citation "Budget 2025-26, para 63, page 12" is checkable by anyone with the PDF. Fixed-size token windows would blur that.
2. **"Previous number + 1" start rule.** Lists inside a paragraph also use "1.", "2.", so a line starting with a number is not enough. A paragraph starts only when the bold lead is the next expected number (a jump of up to 3 is accepted with a warning, anything else is a list item). A missing paragraph therefore shows up as a count mismatch instead of silently merging.
3. **Bold lead as evidence.** In every PDF the paragraph number is bold (the parser flags `lead_bold`); list items are not. The data confirmed it: all 912 numbers were found this way.
4. **Headings are confirmed by what follows.** A bold, short, non-sentence line is a heading only if the next thing is a paragraph start (or a Part/annexure marker). A bold scheme name in the middle of a sentence is therefore never mistaken for a heading. Wrapped headings are joined; stacked headings ("Priority 1: Agriculture > Transforming research") keep both levels with a separator.
5. **Body = from paragraph 1 to the first annexure marker.** The cover, contents page, title block and salutation are skipped; annexure tables are cut off. Marker forms differ by year ("Annex to Part A", "Annexures to Part A", "Annexure to Part – A"), so the matcher is `^annex(ure|ures)?`.
6. **Never publish a bad parse.** If a speech fails its checks its new paragraphs are not written and the previous ones stay (the same "never break what works" rule as Phase 1). The report says why.
7. **Contextual chunk text (A2).** `Budget 2025-26 | Part A | Agriculture | Para 63 | <text>` is what Phase 3 will embed, so a short paragraph such as "This will be done in 3 years." still carries its subject. The stored `text` stays exactly as in the speech for quoting.
8. **Amounts stored as written.** No conversion (a quote must match the speech). Each hit has character offsets, and a test proves every amount is a verbatim substring.
9. **Deterministic and atomic.** Same lines → byte-identical `paragraphs.jsonl`; written to a temp file then renamed. `text_hash` lets Phase 3 re-embed only changed paragraphs.

## 5. How Phase 2 connects to Phase 0 and 1

- **Phase 0:** thresholds come from `config/policytrail.yaml` through the `Settings` model, not constants in code.
- **Phase 1:** input is `data/processed/<id>.lines.jsonl`; speech label, date, order and the five-year window come from the manifest (`in_window`), so a speech that rolls out of the window drops out of `paragraphs.jsonl` and a new one is picked up with no code change.
- **Phase 1 fix made while testing Phase 2:** superscript ordinals were printed as "1 st April" and "75 th year". The cleaner now repairs them ("1st", "75th"). A `CLEAN_VERSION` stamp in the state file makes `ingest` rebuild stored lines automatically when cleaning rules change, so a rule change can never leave stale data behind.
- **Phase 3 hand-off:** `paragraphs.jsonl` rows carry `id`, `context_text` (embed this), `text_hash` (cache key), `part`, `section`, `prev_id`/`next_id` (window retrieval), `amounts`.

## 6. Real findings from the data (good to mention)

- Every speech has a different look: the Interim speech uses a 14 pt font and wide line spacing; 2022-23 writes "119 ." with a space before the full stop and uses "Annex to Part A"; 2026-27 repeats a "Part A" heading inside Part A and puts "Hon'ble Speaker Sir," *between* the Part B heading and paragraph 98. Each of these was found by running the segmenter on the real lines and is now a named test.
- Part A is implicit (no marker at the start); only "PART B" is a real switch. Numbering continues across the Parts (it does not restart).
- Paragraphs crossing a page: 8–19 per speech; they are single records with `page_start` ≠ `page_end`.
- In 2025-26 the section heading "Aatmanirbharta in Pulses" is printed above a paragraph about edible oilseeds as well; the record follows the PDF layout, not the topic.
- The Interim speech has no annexures; the full speeches put "Annexure to Part A/B" after the closing "Jai Hind".

## 7. Likely interview questions

**Q: Why paragraphs and not fixed-size chunks?** The unit of citation in a budget speech is the numbered paragraph; it is also a natural unit of meaning (about 40–60 words). Fixed windows would split or merge paragraphs and break "para 63" citations.

**Q: How do you tell a paragraph number from a list number?** Bold lead plus the sequence rule: the number must be the previous + 1. A list "3." in the middle of paragraph 10 can never be the next paragraph (11).

**Q: What if the PDF layout changes next year?** The checks catch it: the last number must match the configured count (for a new speech there is only a warning, because no count is configured yet) and numbering must be continuous. A failing speech is not published and the old data stays.

**Q: How did you verify correctness?** Three layers: structural checks inside the pipeline (counts equal the last printed number), 160 automated tests (synthetic lines, a synthetic PDF through Phase 1 and 2, and real-data tests including exact paragraphs read off the PDFs), and manual spot checks of random paragraphs.

**Q: Why store amounts at this stage?** They are cheap and deterministic to extract with rules, they feed the "key figures" on timeline cards later, and keeping them as written avoids the model inventing or converting numbers.

**Q: What are the known limits?** Headings are heuristic (bold + short + followed by a paragraph); a new layout with non-bold headings would show as paragraphs without sections, not as wrong text. Tables inside the body (not in annexures) are kept as part of their paragraph. Hindi versions are out of scope.

## 8. How to demo it

```powershell
policytrail ingest                      # cleans changed speeches, then segments all six
Get-Content data\processed\ingest_report.md
pytest -q                               # 160 tests
```
