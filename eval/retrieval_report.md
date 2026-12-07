# Retrieval report (Phase 4)

Gold set: 30 themes x 6 speeches = 180 pairs (145 mention, 35 no mention). One AI-assisted labeler (see eval/gold.yaml); labels were fixed before any threshold was tuned.

## Gate

Fused score = cross-encoder logit + 6 when the paragraph holds a whole-word theme term. Speech score = best fused paragraph + 4 x ln(1 + paragraphs naming a term); a speech is a *mention* when that score reaches T. A mention returns paragraphs at or above -3 (max 8).

* Calibrated on all 30 themes: **T = 6.43**, borderline band [4.43, 6.43)
* In the band: 5 of 145 mentioned pairs and 2 of 35 no-mention pairs (what the optional Groq yes/no can still fix).
* The lexical bonus (6), count weight (4) and paragraph floor (-3) were picked by looking at all 180 pairs, so the out-of-fold numbers below are slightly optimistic; only the threshold itself is cross-validated.

## Out-of-fold decision quality (5 folds, theme-disjoint)

Threshold fitted on 4 folds of themes, applied to the 5th. 95% intervals resample whole themes (2000 bootstrap draws), because the 6 speeches of one theme are not independent.

| metric | value [95% CI] |
|---|---|
| precision | 0.971 [0.941, 0.993] |
| recall | 0.910 [0.856, 0.958] |
| f1 | 0.940 [0.908, 0.966] |
| accuracy | 0.906 [0.861, 0.944] |
| balanced accuracy | 0.898 [0.834, 0.948] |
| specificity (no-mention correct) | 0.886 |

Confusion: TP 132, FP 4, FN 13, TN 31. Always answering "mention" would score accuracy 0.806.

## Paragraphs

* Gold paragraph recall (gate output, max 8 per speech, out-of-fold thresholds): **0.856** of 313 gold paragraphs; 0.903 of mentioned pairs return at least one.
* Gold paragraphs were chosen from the top retrieved candidates, so this is recall against *reviewed candidates*, not against an exhaustive read of every speech.

## Ablation (what each stage adds)

Top-8 paragraphs per speech for the 145 mentioned pairs. McNemar is exact, on the per-pair hit/miss change versus the row above.

| variant | speeches with a gold paragraph in top-8 | gold paragraph recall@8 | vs previous (McNemar p) |
|---|---|---|---|
| A  global vector top-k (no per-speech split) | 138/145 = 0.952 | 0.911 | - |
| B  per-speech vector search | 141/145 = 0.972 | 0.946 | 0.250 (+3/-0) |
| C  + BM25 hybrid (RRF) | 145/145 = 1.000 | 0.997 | 0.125 (+4/-0) |
| D  + theme expansion | 144/145 = 0.993 | 0.990 | 1.000 (+0/-1) |
| E  + cross-encoder rerank and lexical bonus | 144/145 = 0.993 | 0.962 | 1.000 (+1/-1) |

## Checks

* Every speech present: the engine returned one result per speech (6) for every timed theme run.
* Absence audit: of 43 "No mention" results, 22 still had a literal theme term in the speech; 22 of those list it in the audit notes.
* Artificial Intelligence row: 2022-23: mention (High) ok; 2023-24: mention (High) ok; 2024-25-interim: no_mention (High) ok; 2024-25: no_mention (High) ok; 2025-26: mention (High) ok; 2026-27: no_mention (Low) WRONG

* Latency (scan + gate, serving profile, excl. any Groq call): mean 2.5 s, max 2.9 s over 6 themes (target < 3 s).

## Second labeler

Pending: eval/gold_second_labeler.yaml holds 36 pairs (20%) for a second person to label without looking at the gold file. Fill them in and re-run `policytrail eval-retrieval`; Cohen's kappa is then reported here.

## Out-of-fold errors

| kind | theme | speech | score | T | automatic cause |
|---|---|---|---|---|---|
| FN | Artificial Intelligence | 2026-27 | 6.03 | 6.94 | threshold: gold paragraph scored far below the threshold |
| FN | Pulses and oilseeds | 2022-23 | 5.74 | 7.02 | threshold: gold paragraph scored far below the threshold |
| FN | Pulses and oilseeds | 2024-25-interim | -4.93 | 7.02 | threshold: gold paragraph scored far below the threshold |
| FN | Fisheries | 2022-23 | 1.84 | 6.78 | threshold: gold paragraph scored far below the threshold |
| FN | Startups | 2026-27 | 4.37 | 5.88 | threshold: gold paragraph scored far below the threshold |
| FN | Semiconductors and electronics | 2023-24 | 6.59 | 7.02 | threshold: gold paragraph scored far below the threshold |
| FN | Semiconductors and electronics | 2025-26 | 3.91 | 7.02 | threshold: gold paragraph scored far below the threshold |
| FP | Roads and highways | 2023-24 | 10.08 | 6.14 | passing mention: the best paragraph names a theme term but is not about it |
| FN | Green energy and climate | 2025-26 | 4.18 | 6.78 | threshold: gold paragraph scored far below the threshold |
| FN | Green energy and climate | 2026-27 | 0.64 | 6.78 | threshold: gold paragraph scored far below the threshold |
| FN | Electric vehicles | 2026-27 | -2.13 | 6.14 | threshold: gold paragraph scored far below the threshold |
| FP | Critical minerals | 2024-25-interim | 9.97 | 6.94 | passing mention: the best paragraph names a theme term but is not about it |
| FN | Customs duty | 2024-25-interim | 6.27 | 7.02 | threshold: gold paragraph scored far below the threshold |
| FP | Digital public infrastructure | 2026-27 | 6.68 | 5.88 | passing mention: the best paragraph names a theme term but is not about it |
| FP | Tourism | 2022-23 | 7.52 | 6.14 | passing mention: the best paragraph names a theme term but is not about it |
| FN | Banking and insurance | 2024-25-interim | 6.13 | 6.78 | threshold: gold paragraph scored far below the threshold |
| FN | Banking and insurance | 2024-25 | 6.15 | 6.78 | threshold: gold paragraph scored far below the threshold |

Causes: passing mention 4, threshold 13.
