# Phase 4 summary: retrieval (interview prep)

## What it does
Given a theme, return for **every** speech either its relevant paragraphs or a justified "No mention" with a
confidence label and the three closest paragraphs. No LLM generation yet.

Pipeline (`src/policytrail/online/`): `expand` (theme dictionary + optional Groq terms) -> `retrieve`
(per speech: BM25 top 30 + vector top 30 + vector of the expanded query, merged by Reciprocal Rank Fusion,
k = 60) -> `audit` (whole-word, alias-aware, hyphen/space-tolerant sweep of every paragraph; fuzzy only for
terms of 6+ characters, 1 edit; hits are force-scored) -> `rerank` (cross-encoder, local) -> `gate`
(calibrated threshold + borderline band + confidence) -> optional `judge` (Groq yes/no, borderline only).

## Decisions worth explaining
* **Per-speech search**, not a global top-k: a global search lets one speech crowd out the others, and the
  product must answer for all six.
* **Fused score** = cross-encoder logit + 6 when the paragraph literally names a theme term. The MS-MARCO
  cross-encoder under-scores literal mentions (it missed AI in 2026-27); the literal term is strong evidence.
  This lifted the pair-level AUC from 0.91 to 0.95.
* **Speech score** = best fused + 4 x ln(1 + paragraphs naming a term): a theme named in many paragraphs is
  a mention even when no single paragraph scores high. Paragraph floor (-3) is tuned separately for paragraph recall.
* **Calibration** = 5-fold, theme-disjoint cross-validation (the six speeches of one theme are not
  independent), out-of-fold metrics, theme-cluster bootstrap CIs. Threshold = middle of the best plateau.
* The absence audit never decides; it only guarantees that a literal hit is *shown* ("term present, not about the theme").
* Without a Groq key everything still works (expansion and the borderline check are skipped).

## Results (see `eval/retrieval_report.md`, out-of-fold, 180 pairs)
| target | result |
|---|---|
| year-level accuracy >= 90% | 0.906 [0.861, 0.944] met |
| "No mention" recall >= 85% | 0.886 met |
| "No mention" precision >= 90% | **0.70, missed** (13 real mentions called "No mention") |
| paragraph recall >= 85% | 0.856 met (against reviewed candidates) |
| latency < 3 s | 2.5 s mean, 2.9 s max (8 threads, laptop) met |
| per-speech beats global top-k, McNemar p < 0.05 | **not significant** (p = 0.25, +3/-0 on paragraph hit) |
| AI 2022-23 / interim / 2024-25 | all as labelled; AI 2026-27 is wrong but flagged Low (borderline) |
| every speech present, absence audit | pass |

## Honest limits
* One AI-assisted labeler. `eval/gold_second_labeler.yaml` holds 36 pairs for a human second labeler;
  Cohen's kappa >= 0.8 is **not yet measured**.
* Lexical bonus / count weight / paragraph floor were chosen looking at all 180 pairs: out-of-fold numbers
  are slightly optimistic. Only the threshold is cross-validated.
* Groq expansion and the borderline judge are tested with a fake transport only (no key available).
* The 13 false "No mention" are mostly weak-vocabulary themes (Green energy 2026-27, EV 2026-27, Banking);
  the dictionary and the borderline LLM check are the levers.
