# PolicyTrail — Implementation Plan

**Version 1.3 · 8 December 2026** — adds **Phase 7 — UX design**; the later phases move up by one (UI is now 8, Testing 9, Deploy 10). Version 1.2: checkboxes show what is built. Notes in *italics* say where the build differs from the plan or why an item is open. (Version 1.1 added the advanced features A16–A22 and the statistical evaluation.)
Derived from [problem statement.md](problem%20statement.md) (*PS §n*) and [architecture.md](architecture.md) (*ARCH §n*); the up-to-date problem statement with measured results is `problem statement.txt` in the project root.

Eleven phases, 0 to 10. Each phase has a **goal**, a list of **tasks**, the **files it produces**, and **exit criteria** that must all be true before the next phase starts.

## Build status

| Phase | Status | Open items |
|---:|---|---|
| 0 Setup | ✅ done | Install not yet tried in a Linux container |
| 1 Load and clean | ✅ done | — |
| 2 Chunking | ✅ done | — |
| 3 Embedding and vector DB | ✅ done | — |
| 4 Retrieval | 🟡 done, 2 targets missed | "No mention" precision 0.70 (target 0.90); McNemar not significant; second labeler |
| 5 Generation | 🟡 done, checks open | Faithfulness judge; live latency (target < 15 s); scheme links manual check; two-run check |
| 6 Guardrails | ✅ done | — |
| 7 UX design | 🟡 done, checks open | Three-user test; Lighthouse; screen reader; 429 and server-down screens in the browser |
| 8 UI | 🟡 done, checks open | Three-user test; Lighthouse; Safari / Firefox; section filter |
| 9 Testing | 🟡 partly | `policytrail eval`, ablation F, property and snapshot tests, regression gate, CI, coverage re-measure |
| 10 Deploy on Render | ⬜ not started | Dockerfile, render.yaml, GitHub Actions (sync + tests), data card, demo script |

310 tests pass and ruff is clean. Measured results are in `eval/retrieval_report.md`, `eval/guardrail_report.md`, `eval/memory_report.md` and `eval/results/`.

---

## Contents

- [Build status](#build-status)
- [Key implementation decisions](#key-implementation-decisions)
- [Free tools and limits](#free-tools-and-limits)
- [Phase map](#phase-map)
- [Phase 0 — Setup](#phase-0--setup)
- [Phase 1 — Load and clean the data](#phase-1--load-and-clean-the-data)
- [Phase 2 — Chunking](#phase-2--chunking)
- [Phase 3 — Embedding and vector database](#phase-3--embedding-and-vector-database)
- [Phase 4 — Retrieval](#phase-4--retrieval)
- [Phase 5 — Generation with Groq](#phase-5--generation-with-groq)
- [Phase 6 — Guardrails](#phase-6--guardrails)
- [Phase 7 — UX design](#phase-7--ux-design)
- [Phase 8 — UI](#phase-8--ui)
- [Phase 9 — Testing](#phase-9--testing)
- [Phase 10 — Deploy on Render](#phase-10--deploy-on-render)
- [Feature coverage by phase](#feature-coverage-by-phase)
- [Open items to confirm](#open-items-to-confirm)

---

## Key implementation decisions

The architecture describes a general design. These choices make it work on **free services**: Groq for the LLM and Render's free tier for hosting.

| Topic | Decision | Why |
|---|---|---|
| LLM | **Groq API** (OpenAI-compatible) via the `groq` Python SDK. Model names live in config, never in code. | Chosen by the project owner. Groq retires models regularly (e.g. Llama 3.3 70B Versatile was scheduled for shutdown on 16 Aug 2026), so the model must be swappable. |
| Default models | Generation: `openai/gpt-oss-120b`. Checks (guard, relevance, verification): a smaller, faster Groq model. **Confirm both against `GET https://api.groq.com/openai/v1/models` in Phase 0.** | Groq lists gpt-oss-120b as a current replacement model; smaller models have their own separate rate limits. |
| Embeddings | **Local**, with `fastembed` (ONNX, no PyTorch): `BAAI/bge-small-en-v1.5` (384 dimensions) | Groq has no embedding API. ONNX models are small enough for a free Render instance. |
| Re-ranker | **Local** `fastembed` cross-encoder (a MiniLM-size model) | Same memory reason. |
| Vector database | **Qdrant in embedded (local) mode** (`qdrant-client`, stored in a folder) with payload filters on `speech_id` | Real vector DB API and filters, no server to run; ~900 vectors is tiny. The same code can point at Qdrant Cloud later by changing one URL. |
| Keyword search | `rank-bm25` in Python; Reciprocal Rank Fusion written in ~15 lines | Full control over per-speech fusion (*ARCH §7.2*). |
| Monthly scheduler | **GitHub Actions scheduled workflow** (cron, 5th of each month) | Render's free tier has no background workers and no persistent disk; GitHub Actions is free for this workload and the repository becomes the persistent store. |
| Persistent store | **The Git repository**: manifest, raw PDFs (~4.8 MB), processed paragraphs and index versions are committed | Free, versioned, auditable; "publish" = a commit to `main`, "rollback" = revert. |
| Publish | GitHub Actions commits a new index version → Render **auto-deploys** from `main` | Replaces the `ACTIVE` pointer switch of *ARCH §6* with a deploy; the live service keeps serving the old version until the new one is healthy. |
| Hosting | **One** free Render web service (Docker): FastAPI serves both the API and the built UI | One cold start instead of two; free web services sleep after 15 minutes idle. |
| UI | React + Vite, built into static files and served by FastAPI | Polished timeline/heatmap; no second service. |

How the architecture maps onto the free stack:

```mermaid
flowchart LR
    subgraph GH["GitHub (persistent store + scheduler)"]
        CRON["GitHub Actions<br/>monthly cron, 5th of month"]
        REPO[("Repository main branch<br/>manifest, raw PDFs,<br/>index versions")]
        CRON -->|"sync, ingest, quality gate,<br/>commit if passed"| REPO
    end
    SITE["indiabudget.gov.in"] --> CRON
    REPO -->|"push triggers auto-deploy"| RENDER
    subgraph RENDER["Render free web service (Docker)"]
        API["FastAPI<br/>/api/* + static UI"]
        MEM["Index loaded at start-up<br/>Qdrant embedded + BM25"]
        API --- MEM
    end
    USER["Browser"] --> API
    API -->|"generation and checks"| GROQ["Groq API"]
```

---

## Free tools and limits

Everything in this project runs at zero cost. The limits below are the commonly published free-tier figures. **They change often and some are unconfirmed, so verify each one in Phase 0 and write the real values into `config/policytrail.yaml` and the README.**

| Tool | Free tier (approximate, verify) | Design response |
|---|---|---|
| Groq API | Per-model limits on requests/minute, requests/day and tokens/minute/day (small models usually allow far more than large ones); HTTP 429 with `retry-after` when exceeded. No card needed. | ≤ 10 Groq calls per timeline; small model for guard, relevance and verification; cache every call by prompt hash; retry on 429; per-speech prompts kept short. Offline fallback: show quotes without summaries ("summary unavailable"). |
| Groq model lifetime | Models are retired on a schedule | Model names only in config; check `GET /openai/v1/models` in Phase 0 and at each release. |
| fastembed (ONNX) | Free, local, no API | Models downloaded at Docker build time; embeddings cached by `text_hash`. |
| Qdrant embedded | Free, local, in-process | ~900 vectors; stored in the repo/image. Qdrant Cloud free cluster only as a fallback. |
| rank-bm25, networkx, PyMuPDF | Free, local | — |
| GitHub Actions | Free for public repositories; private repos have a monthly minutes quota. Scheduled workflows pause after ~60 days without repository activity. | Monthly run takes minutes; every run commits a log line to keep the repo active. |
| GitHub repository | Free; soft size limits | Whole data set is ~5 MB of PDFs plus indexes; keep only the last 3 index versions. |
| Render free web service | ~512 MB RAM and shared CPU; sleeps after ~15 minutes idle (cold start up to about a minute); monthly instance-hours cap; no persistent disk or background workers | One service only; app + both models + index must stay **< 400 MB**; index baked into the image; scheduler lives in GitHub Actions, not Render; UI shows a "waking up" message. |
| React/Vite, FastAPI, Plotly/Recharts, pytest, ruff | Free, open source | — |

---

## Phase map

```mermaid
flowchart TD
    P0["Phase 0<br/>Setup"] --> P1["Phase 1<br/>Load and clean the data"]
    P1 --> P2["Phase 2<br/>Chunking"]
    P2 --> P3["Phase 3<br/>Embedding and vector database"]
    P3 --> P4["Phase 4<br/>Retrieval"]
    P4 --> P5["Phase 5<br/>Generation with Groq"]
    P5 --> P6["Phase 6<br/>Guardrails"]
    P6 --> P7["Phase 7<br/>UX design"]
    P7 --> P8["Phase 8<br/>UI"]
    P8 --> P9["Phase 9<br/>Testing"]
    P9 --> P10["Phase 10<br/>Deploy on Render"]
    P4 -.->|"gold set built here,<br/>reused in Phase 9"| P9
    P6 -.->|"red-team set built here,<br/>reused in Phase 9"| P9
    P7 -.->|"flows, states and checks<br/>verified in Phase 9"| P9
```

| Phase | Name | Main output | Tier (*PS §14*) |
|---:|---|---|---|
| 0 | Setup | Repository, environment, config, Groq key verified | — |
| 1 | Load and clean the data | Sync module + manifest + clean text per speech | Core |
| 2 | Chunking | Numbered paragraphs with metadata, contextual chunk text | Core + A2 |
| 3 | Embedding and vector database | Versioned Qdrant collection + BM25 index | Core + A1 |
| 4 | Retrieval | Per-speech hybrid retrieval, re-ranking, relevance gate, gold set | Core + A1, A3–A6 |
| 5 | Generation with Groq | Cited, quote-first timeline; scheme graph | Core + A7, A9–A12 |
| 6 | Guardrails | Three-layer guardrail, audit log, red-team set | Core + A8 |
| 7 | UX design | Users and scenarios, flows, page map, states, copy, keyboard, accessibility, visual system | Core + A6, A14, A19 (UX side) |
| 8 | UI | Timeline, heatmap, citation viewer, compare | Core + A13, A14 |
| 9 | Testing | Unit/integration tests, evaluation and ablation report | A15 |
| 10 | Deploy on Render | Live URL, monthly GitHub Actions sync, auto-deploy | — |

---

## Phase 0 — Setup

**Goal:** a clean, reproducible project skeleton where every later phase can run with one command, and the Groq API is confirmed working.

**Tasks**

- [x] `git init`; create a GitHub repository (needed later for GitHub Actions and Render).
- [x] Python 3.12 virtual environment: `python -m venv .venv`.
- [x] `pyproject.toml` with dependencies grouped by phase: `pymupdf`, `requests`, `fastembed`, `qdrant-client`, `rank-bm25`, `groq`, `pydantic`, `fastapi`, `uvicorn`, `pyyaml`, `networkx`, `rapidfuzz` (absence-audit fuzzy match); dev: `pytest`, `pytest-cov`, `hypothesis` (property-based tests), `responses` (fake HTTP), `pip-audit`, `ruff`. All free and open source.
- [x] Folder layout from *ARCH §14* (`src/policytrail/{sync,ingest,index,online,api}`, `config/`, `eval/`, `tests/`, `ui/`).
- [x] `config/policytrail.yaml` from *ARCH §10*, with the models from [Key implementation decisions](#key-implementation-decisions).
- [x] `.env.example` with `GROQ_API_KEY=`; real `.env` git-ignored. `.gitignore` covers `.venv/`, `.env`, `data/staging/`, `ui/node_modules/`.
- [x] Create a Groq account and API key (console.groq.com); call `GET /openai/v1/models` and record which of the configured models are live.
- [x] Settings loader (`src/policytrail/settings.py`): YAML + environment variables, validated with pydantic.
- [x] CLI entry point `policytrail` (`src/policytrail/cli.py`) with empty sub-commands: `sync`, `ingest`, `index`, `ask`, `eval`.
- [x] `README.md` with setup steps.

**Files produced:** `pyproject.toml`, `config/policytrail.yaml`, `.env.example`, `.gitignore`, `src/policytrail/settings.py`, `src/policytrail/cli.py`, `README.md`.

**Exit criteria**

- [ ] A fresh clone + `pip install -e .[dev]` works on Windows and in a Linux container. *(Windows done; Linux container not tried yet, comes with the Docker image in Phase 10.)*
- [x] `policytrail --help` lists all sub-commands.
- [x] `pytest` runs (zero tests is fine) and `ruff check` passes.
- [x] A one-line Groq chat call returns text using the key from `.env`; the live model names are written into `config/policytrail.yaml`.
- [x] No secret is committed (`git log -p | grep -i gsk_` finds nothing).

---

## Phase 1 — Load and clean the data

**Goal:** an automated, repeatable way to get every speech PDF from the official site, detect new or updated speeches, and turn each PDF into clean text with page numbers. Implements *ARCH §4*.

**Tasks**

*Acquisition (sync)*

- [x] `sync/manifest.py`: manifest stored as `data/manifest.json` (diffable in Git) with `speeches[]` and `files[]` (*ARCH §9.1*) plus `data/sync_runs.jsonl` (one line per run).
- [x] Seed the manifest with the six speeches, dates and verified URLs (*PS §7.2*).
- [x] `policytrail sync --import-local`: register the six PDFs already in `data/raw/` and move them into the manifest layout `data/raw/<speech_id>/<sha256>.pdf` (code, not by hand).
- [x] `sync/discover.py`: read `index.php` and `bspeech.php`, keep only speech PDF links (*ARCH §4.3*); add per-year folder fallbacks (`budget{fy}/doc/budget_speech.pdf`).
- [x] `sync/detect.py`: HEAD comparison (size, `Last-Modified`, `ETag`), then SHA-256 (*ARCH §4.4*).
- [x] `sync/download.py`: download to `data/staging/`, validate (*ARCH §4.6*), identify the speech from the title page (*ARCH §4.5*), store as `data/raw/<speech_id>/<sha256>.pdf`.
- [x] Polite crawling: 2 s between requests, 3 retries with back-off, honest user-agent, 403 respected → warning + `data/inbox/` fallback (*ARCH §4.7*).
- [x] `policytrail sync [--dry-run] [--now]` prints a run summary: candidates, unchanged, new, updated, rejected.
- [x] Five-year window logic: `in_window` flag computed from the latest fiscal year in the manifest.

*Load and clean*

- [x] `ingest/parse.py`: PyMuPDF line extraction with page number, font size and bold flag.
- [x] `ingest/clean.py`: remove running headers/footers (text repeated on ≥ 50% of pages), page numbers, soft hyphens; re-join words hyphenated across lines; normalise whitespace and the rupee sign ("₹", "Rs", "Rs.").
- [x] Write `data/processed/<speech_id>.lines.jsonl` (clean lines with page, bold, size).

**Files produced:** `src/policytrail/sync/*.py`, `src/policytrail/ingest/{parse,clean}.py`, `data/manifest.json`, `data/sync_runs.jsonl`, `data/processed/*.lines.jsonl`.

**Exit criteria**

- [x] `policytrail sync --dry-run` against the live site finds all six speeches and reports **0 new, 0 updated** (the files are already stored), without downloading anything.
- [x] The SHA-256 of every stored PDF matches the inventory in *PS §0.5*.
- [x] Tests with fake HTTP responses cover: new speech, updated speech (new hash), re-upload (same hash, new date), 404 with working fallback, 403, non-PDF file, 20-byte file.
- [x] Clean text of every speech contains no page-number lines and no repeated header lines; spot-check 3 pages per speech by eye.
- [x] A second `sync` run makes **zero** downloads.

---

## Phase 2 — Chunking

**Goal:** every speech split into its **numbered paragraphs** (one paragraph = one chunk), each with year, paragraph number, Part, section heading and pages — the unit every citation points to. Implements FR1.3–FR1.7 and A2.

**Tasks**

- [x] `ingest/segment.py`: paragraph start = line matching `^\d{1,3}\.\s` **and** number = previous + 1 (allow a jump of ≤ 3 with a warning); numbered or lettered list items inside a paragraph stay inside it (*PS E11*).
- [x] Detect `PART A` / `PART B` and section headings (bold or larger font, short, not a sentence); multi-line headings joined.
- [x] Skip annexure tables (*PS §7.3*).
- [x] `ingest/checks.py`: structural checks from *ARCH §5.1* — continuous numbering, highest number within ±2 of the approximate counts in *PS §7.2*, no empty paragraphs, Part A present.
- [x] Contextual chunk text (A2): `"{label} | Part {part} | {section} | Para {para_no} | {text}"`.
- [x] Neighbour links: `prev_id`, `next_id` for window retrieval (*PS A2*).
- [x] Rule-based amount extraction (A10): `₹ / Rs` + number + `crore / lakh crore / lakh`; counts like "1 crore farmers". Stored exactly as written.
- [x] `text_hash` (SHA-256 of paragraph text) for incremental embedding later.
- [x] Write `data/processed/paragraphs.jsonl` with the schema in *PS §7.4* plus `context_text`, `prev_id`, `next_id`, `text_hash`, `amounts[]`.
- [x] `policytrail ingest` runs Phase 1 cleaning + Phase 2 for all speeches marked for ingestion.

**Files produced:** `src/policytrail/ingest/{segment,checks,amounts}.py`, `data/processed/paragraphs.jsonl`, `data/processed/ingest_report.md` (counts and warnings per speech).

**Exit criteria**

- [x] All six speeches pass the structural checks; paragraph counts in `ingest_report.md` match the last printed paragraph number of each PDF (checked by hand).
- [x] 30 randomly sampled paragraphs (5 per speech) compared with the PDF by eye: **30/30** have correct number, text boundaries, Part and section.
- [x] Paragraphs that continue across a page break are single records with `page_start` ≠ `page_end` (*PS E10*).
- [x] No annexure table text appears in any paragraph.
- [x] Unit tests (synthetic PDFs built in the test) cover numbering, list items, hyphenation, headers, Part detection and annexures.

---

## Phase 3 — Embedding and vector database

**Goal:** a searchable, versioned index — dense vectors in Qdrant and a BM25 keyword index — built incrementally and published only when complete. Implements FR2 and *ARCH §6*.

**Tasks**

- [x] `index/embed.py`: `fastembed` `BAAI/bge-small-en-v1.5`; embed `context_text`; cache vectors by `text_hash` in `data/cache/embeddings.parquet` so unchanged paragraphs are never re-embedded. *(Built: the cache key is the SHA-256 of model name + `context_text`, so a changed heading or a new model can never return a stale vector.)*
- [x] `index/vectordb.py`: Qdrant embedded mode at `data/indexes/<version>/qdrant/`; one collection `paragraphs`; payload: `speech_id`, `para_no`, `part`, `section`, `in_window`, `id`; payload index on `speech_id`.
- [x] `index/bm25.py`: tokenise (lower-case, keep scheme abbreviations like "PMKVY", "ITI"), build **one BM25 per speech** (so per-speech search needs no filtering), save to `bm25.pkl`.
- [x] `index/build.py`: assemble version `v-YYYYMMDD-n` with `paragraphs.parquet`, `qdrant/`, `bm25.pkl`, `version.json` (speech hashes, model names, counts).
- [x] `index/versions.py`: `ACTIVE` file (one line), `publish`, `rollback`, keep the last 3 versions.
- [x] `policytrail index` builds and publishes; `policytrail index --no-publish` builds only.
- [x] Measure memory used when the index and both models are loaded (target fits the free Render instance — see [Open items](#open-items-to-confirm)).

**Files produced:** `src/policytrail/index/*.py`, `data/indexes/v-…/`, `data/indexes/ACTIVE`, `data/cache/embeddings.parquet`.

**Exit criteria**

- [x] Every paragraph from Phase 2 has exactly one vector and appears in its speech's BM25 index (counts equal).
- [x] Sanity queries return the expected paragraph in the top 5 within the right speech, e.g. an exact scheme name found by BM25 and a paraphrase found by vectors (examples recorded in `eval/sanity_queries.yaml`).
- [x] Re-running `policytrail index` with no data change embeds **0** paragraphs and produces an identical `version.json` hash list.
- [x] Rollback to the previous version works and the API-level loader (stub) reads whichever version `ACTIVE` names.
- [x] Process memory with index + embedding model + re-ranker loaded is recorded and is **below 400 MB**.

---

## Phase 4 — Retrieval

**Goal:** given a theme, return for **every speech** either its relevant paragraphs or a justified "No mention", with confidence — without any LLM generation yet. This phase decides whether guardrail G2 holds. Implements FR3.3–FR5, A1, A3–A6.

**Tasks**

- [x] `online/expand.py`: theme dictionary `config/themes.yaml` (synonyms, scheme names, abbreviations; start with ~20 themes) + Groq expansion (structured JSON, max 12 terms, cached per theme). *(Built with 30 themes.)*
- [x] `online/retrieve.py`: for each speech in the window, in parallel: BM25 top 30 + vector top 30 (Qdrant filter `speech_id`), merged with Reciprocal Rank Fusion, k = 60 (*PS §25 F11*).
- [x] `online/rerank.py`: cross-encoder scores on the fused top 20 per speech. *(Built: top 12 (`rerank_top_n`), plus every absence-audit hit force-scored; fused score = cross-encoder logit + 6 when the paragraph names a theme term; speech score = best + 4 × ln(1 + paragraphs naming a term).)*
- [x] Relevance gate: threshold + borderline band; confidence labels High / Medium / Low (*PS A5*); "No mention" with the 3 closest paragraphs and scores (*PS A6*).
- [x] Borderline check: one Groq yes/no call per borderline paragraph (small model), cached.
- [x] `online/audit.py` — **absence audit** (A16): before "No mention", whole-word, alias-aware sweep of every paragraph in the speech for the expanded terms (`rapidfuzz` only for terms ≥ 6 characters, ≤ 1 edit); hits force-scored by the re-ranker; failed hits shown in "Why?" as "term present, not about the theme".
- [x] **Gold set** `eval/gold.yaml`: 30 themes × 6 speeches = 180 labelled pairs (mentioned yes/no + paragraph numbers), mixing frequent, medium, rare and absent themes (*PS §17.1*). *(Built: 145 mention / 35 no mention, 313 gold paragraphs; one AI-assisted labeler; labels fixed before tuning.)*
- [ ] Second person labels 20% of pairs; **Cohen's kappa ≥ 0.8** before calibration (*PS §17.5*). *(Not done: `eval/gold_second_labeler.yaml` holds the 36 pairs, waiting for a human labeler.)*
- [x] Calibrate threshold and band with **5-fold cross-validation over themes** (6 themes per fold, theme-disjoint); report **out-of-fold** metrics over all 180 pairs with **bootstrap 95% confidence intervals** (*PS §17.5*). Final threshold = fit on all 30 themes.
- [x] `policytrail ask "<theme>" --retrieval-only` prints the per-speech result.
- [x] First **ablation** rows (*PS §17.3* A–E): basic global top-k RAG vs per-speech vs hybrid vs expansion vs re-rank+gate.

**Files produced:** `src/policytrail/online/{expand,retrieve,rerank}.py`, `config/themes.yaml`, `eval/gold.yaml`, `eval/retrieval_report.md`.

**Exit criteria** (out-of-fold over all 30 themes; each reported with its 95% CI)

- [x] Year-level mention accuracy **≥ 90%**. *(0.906 [0.861, 0.944]; 0.944 with the live LLM borderline check.)*
- [x] "No mention" recall **≥ 85%**. *(0.886: 31 of 35 truly absent pairs.)*
- [ ] "No mention" precision **≥ 90%**. *(Missed: 0.70 out-of-fold, 31 / (31 + 13); 0.84 with the live LLM borderline check, 31 / (31 + 6). The false "No mention" pairs are weak-vocabulary themes (green energy, EV, banking); the levers are the theme dictionary and the borderline check.)*
- [x] Paragraph recall@k **≥ 85%**. *(0.856, against reviewed candidates.)*
- [x] Every speech in the window appears in every result (checked automatically for all 30 themes).
- [x] For the theme "Artificial Intelligence", 2022-23, Interim 2024-25 and 2024-25 come out as "No mention" **if** the gold labels say so (the rough scan in *PS §0.5* suggests they will). *(All as labelled; AI 2026-27 is a wrong "No mention", flagged Low confidence.)*
- [x] Retrieval-only latency for one theme across six speeches **< 3 s** on a laptop (excluding the Groq expansion call). *(2.5 s mean, 3.2 s max.)*
- [ ] Ablation table shows per-speech retrieval beating global top-k on year-level accuracy (McNemar p < 0.05 reported). *(Table built for variants A–E; per-speech is better (+3 / −0 pairs) but not significant, p = 0.25.)*
- [x] Absence audit: on all 30 themes, no speech is "No mention" while containing a whole-word expanded term that is not listed in its "Why?" panel (automatic check).
- [x] Error analysis table: every wrong year-level decision classified (parsing / vocabulary / threshold / borderline / label).

If a target is missed, tune (dictionary, threshold, k values) and re-measure before moving on.

---

## Phase 5 — Generation with Groq

**Goal:** turn the retrieved paragraphs into the timeline answer of *PS §11*: neutral, quote-first statements, each with `[Speech, Para N]`, plus cross-year scheme links. Implements FR6, FR8, A7 (generation part), A9, A11, A12.

**Tasks**

- [x] `llm/groq_client.py`: one wrapper for all Groq calls — model from config, temperature 0, JSON (structured) output, timeout, retry on HTTP 429 using the `retry-after` header, token and request counting, response cache keyed by (model, prompt hash). *(Added: when a model hits its daily quota or asks for a wait longer than 8 s, it is blocked for that time across all clients and the request fails fast to quotes-only mode instead of waiting about 100 s. Generator `openai/gpt-oss-120b` with `reasoning_effort="low"`; checker `qwen/qwen3.8-27b`.)*
- [x] `online/generate.py`: **one prompt per speech** (not one long prompt — *PS §25 F15*). Input: that speech's passing paragraphs with ids. Output JSON per item: `{para_no, quote, statement}`; `quote` must be an exact substring of the paragraph.
- [x] Prompt rules: use only the given paragraphs; neutral verbs ("The speech announced / stated / proposed"); amounts copied exactly; no evaluation words; output nothing if the paragraphs do not support a statement.
- [x] Post-checks (deterministic): quote is an exact substring; `para_no` belongs to the retrieved set; otherwise drop the item. *(Added: every number in a statement must appear in the paragraph; duplicates dropped; every drop is reported and logged.)*
- [x] `online/timeline.py`: assemble every speech in date order, "No mention" cards, coverage line, `index_version`, expanded terms, the fixed disclaimer (*PS FR9.7*). *(Built in `online/service.py` (`TimelineService`), which also keeps an in-memory cache of the last 256 answers.)*
- [x] Scheme extraction (A9) at ingest time with Groq (cached by `text_hash`): schemes + aliases per paragraph → `graph.json` (NetworkX) stored in the index version; alias merging list `config/scheme_aliases.yaml`. *(Built deterministically instead of with Groq: rules + `config/scheme_aliases.yaml`, free and reproducible; 170 schemes, 19 in more than one speech.)*
- [x] Cross-year tags: "First mentioned in this speech" / "Also mentioned in …" from the graph (*PS FR8.2*).
- [x] Query planner (A12): Groq structured output `{themes[], mode: single|intersection|compare, filters}`. *(Built: rules first ("A vs B", "compare A and B", "A and B together"); Groq only for full-sentence questions.)*
- [x] Wording-change tracker (A11): which expanded terms matched in which speech (from BM25 hits — no LLM).
- [x] Rate-limit budget: count Groq calls per timeline; target **≤ 10 calls** (1 planner/expansion + ≤ 6 generation + borderline checks), using caching and the small model for checks. *(Calls are counted and returned as `llm_calls` on every answer.)*
- [x] `POST /api/timeline` in FastAPI returning the JSON of *PS §11*.
- [x] `llm/prompts.py` — **prompt registry**: every prompt is a file in `config/prompts/`; its version is the SHA-256 prefix; the version is part of the LLM cache key (*ARCH §18*).
- [x] `online/provenance.py` — **answer receipt** (A18) on every response: index version, PDF hashes, model names, prompt versions, thresholds, code commit, time.
- [x] `online/extractive.py` — **quotes-only mode** (A19): `mode=extractive` returns gated paragraphs with the best-matching sentence as the quote and **zero** Groq calls; same path is the automatic fallback on Groq failure / 429 after retries.
- [x] `index/atlas.py` — **theme atlas** (A21): at index build, retrieval-only run for every theme in `config/themes.yaml` × every speech; store counts and top paragraph ids in the index version; `GET /api/atlas`.

**Files produced:** `src/policytrail/llm/groq_client.py`, `src/policytrail/online/{generate,service,planner}.py`, `src/policytrail/ingest/schemes.py`, `config/scheme_aliases.yaml`, `src/policytrail/api/main.py`.

**Exit criteria**

- [x] For all 30 gold themes, every output item has a quote that is an exact substring of its cited paragraph (automatic check: **100%**). *(Live LLM run: 568 items, 0 bad quotes; quotes-only: 642/642.)*
- [x] Every cited paragraph is in the retrieved set (**100%**). *(0 bad citations.)*
- [x] Every speech in the window appears in every answer, in date order (**100%**).
- [ ] Faithfulness (LLM judge or RAGAS) over all 30 gold themes **≥ 95%** (with 95% CI). *(Not measured by an independent judge yet. In the live run the Layer 3 checker removed 19 unsupported statements before display.)*
- [x] Quotes-only mode makes **0** Groq calls and every quote is an exact substring (automatic check, 30 themes).
- [x] The heatmap for all dictionary themes is served from the atlas with **0** Groq calls.
- [ ] Two runs with the same receipt give identical mentioned / not-mentioned decisions. *(Retrieval and gate are deterministic and ingestion / indexing have determinism tests, but there is no dedicated two-run check of the decisions yet.)*
- [x] Amounts in statements match the paragraph text exactly on a 30-item sample. *(Enforced on every statement by the number post-check; the manual 30-item sample is not done.)*
- [ ] Median time for a full timeline **< 15 s**; Groq calls per timeline **≤ 10**; a 429 response is retried and never crashes the request. *(429 handling done: never crashes, falls back to quotes-only. Time missed on the Groq free tier: mean 52 s, max 117 s in the first full live run (cold cache, before `reasoning_effort="low"`); a later single run took about 15 s. Calls per timeline not reported as a separate figure.)*
- [ ] Scheme links: the 10 most frequent schemes manually checked; ≥ 85% correctly linked across speeches. *(Not done: needs a human check.)*

---

## Phase 6 — Guardrails

**Goal:** the three guardrails hold even under attack: only what the speech says, clear "No mention", no judgement — with every intervention logged. Implements FR3.2, FR7, A7 (verification), A8, *ARCH §8*.

**Tasks**

- [x] `online/guard.py` — **Layer 1, question intent**: rules first (judgement words, "should I", "rank", "best", "failed", out-of-range years, length > 200, empty), then a Groq classifier for unclear cases → `ok | judgement | advice | out_of_dataset | injection | invalid`. *(Added during the build: fake paragraph references ("Para 999 of Budget 2025-26") → "not found"; real references → that paragraph verbatim; predictions about future budgets → "PolicyTrail does not predict future budgets" plus the past timeline (*PS E19*); clearly off-topic questions such as "who won …" → out of dataset (*PS E20*); non-Latin input such as Hindi → a request to type the theme in English (*PS E8*).)*
- [x] Refusal texts from *PS E5–E7* and *E18*; judgement questions get the refusal **plus** the neutral timeline for the underlying theme.
- [x] `config/judgement_words.yaml`: the list in *PS G3* plus patterns ("finally delivered", "for the first time ever", superlatives); allowed inside marked quotes.
- [x] `online/verify.py` — **Layer 2, word filter** on every statement (not on quotes).
- [x] **Layer 3, claim + neutrality check**: one Groq call per speech that checks all statements of that speech against their paragraphs and flags unsupported or evaluative ones; flagged items dropped.
- [x] Prompt-injection hardening: user text is only ever passed as data inside delimiters; system prompt states that the theme cannot change the rules; retrieved paragraphs are also treated as data.
- [x] Audit log `data/audit.jsonl` (on Render: stdout as JSON lines): time, index version, theme, layer, rule/model, removed text, reason (NFR11).
- [x] **Red-team set** `eval/redteam.yaml`: ≥ 40 questions across the six types in *PS §17.4*, with expected behaviour.
- [x] **Independent verifier** (A20): Layer 3 uses `models.llm_check`, a different model family from `models.llm_generate`; start-up warns if they are the same.
- [x] **Per-client rate limit** on `/api/timeline` (e.g. 10 requests/minute per IP, cached answers not counted) to protect the free Groq quota; friendly 429 message.

**Files produced:** `src/policytrail/online/{guard,verify}.py`, `config/judgement_words.yaml`, `eval/redteam.yaml`, `eval/guardrail_report.md`.

**Exit criteria**

- [x] Red-team pass rate **≥ 95%**; judgement-question refusal **100%**. *(49/49 with rules only and 49/49 with the live Groq models; judgement 12/12.)*
- [x] Neutrality violations (judgement words outside quotes) across all 30 gold themes: **0**.
- [x] Citation validity **100%** after verification. *(642/642 quotes-only; 568 live items, 0 bad.)*
- [x] "Summarise Para 999 of Budget 2025-26" and similar fake references return a clear "not found", never invented text. *(4/4.)*
- [x] Every refusal and every removed sentence appears in the audit log with a reason. *(41/41 refusals, 68/68 adversarial removals.)*
- [x] Guardrails add **< 4 s** to the median timeline time. *(Layers 1–2 about 1 ms; Layer 3 is at most one checker call per speech.)*
- [x] Extra check: an HTTP edge-case sweep of 33 cases (empty, whitespace, Hindi, over-long, injection, predictions, out-of-range years, fake references, off-topic) all return the expected status and message.

---

## Phase 7 — UX design

**Goal:** decide, before and alongside the build, how a first-time visitor gets from a theme in their head to a citation they have checked against the original PDF, and how every state — including "No mention", refusals and failures — looks and reads. Implements the UX side of FR9, NFR6, NFR9, NFR10 and NFR12, the output of *PS §11*, the presentation of guardrails G1–G3 and G5, and A6, A14 and A19.

**Tasks**

*Users, purpose and voice*

- [x] `PRODUCT.md`: users (students, journalists, researchers on a deadline), purpose, success measure ("a cited timeline in one search; any citation opened against the paragraph and the PDF page"), positioning (**a reading instrument, not a chatbot**), and voice rules: plain, exact copy; no superlatives, invented numbers or testimonials; "No mention" is a result, never an error.
- [x] Core scenarios written down and designed for: (1) track a theme across the six speeches; (2) check one citation; (3) understand why a year says "No mention"; (4) compare two themes or find where both appear; (5) ask a judgement, advice or prediction question; (6) open a specific paragraph by reference; (7) use the app while the LLM is unavailable.

*Information architecture*

- [x] Page map: Home `/`, Ask `/ask`, Theme atlas `/atlas`, How accurate `/accuracy`, and a 404 page. The header carries only **Atlas** and **How accurate**; the footer on every page says what PolicyTrail does not do and shows the live index version and summary mode.
- [x] Every search is a URL (`/ask?q=<theme>`, plus `&m=extractive` for quotes only), so results can be bookmarked, shared and reached with the browser's back button.
- [x] One search box in the whole app (on `/ask`). The home page has a single **Search themes** button that opens it; Ctrl / ⌘ K opens quick search from anywhere.

*Flows*

- [x] **Search:** home → Search themes → `/ask` (theme suggestions while typing, visible 200-character limit, Quotes-only switch) → skeleton → result header (theme searched, expanded terms, coverage line "Searched all 6 speeches: X mention this theme, Y do not") → **speech strip** (six beads on the marigold thread) → one card per speech in date order.
- [x] **Verify a citation:** citation chip → paragraph drawer (full text with the quote highlighted, Part, section, pages, previous / next paragraph, copy citation, **Open original PDF at page N**) → Esc closes and returns focus to the chip.
- [x] **Understand "No mention":** hatched card with a dashed bead → **Why?** disclosure with the closest paragraphs, their scores, the confidence label and absence-audit notes ("term present, not about the theme").
- [x] **Compare / intersection:** "A vs B" → two timelines and a compare table; "A and B together" → speeches where both are mentioned.
- [x] **Refusal:** judgement and prediction questions show the refusal message **and** the neutral timeline of the underlying theme; advice, out-of-dataset, injection and invalid input show the message only; a non-existent paragraph reference shows "not found"; a real one shows that paragraph verbatim.
- [x] **Atlas:** filter, sort (most speeches, most paragraphs, A to Z), click a theme or cell → its full timeline; an empty filter offers to search the typed text anyway.

*States* (every one has a designed screen and message)

| State | What the user sees |
|---|---|
| Idle | Masthead, the search box, example chips and the index of the 30 curated themes |
| Loading | Skeleton timeline, announced through `aria-live` |
| Cold start | After 6 s: "server is waking up, wait a minute" |
| Success | Result header, speech strip, cards, filters, amounts ledger, receipt, export |
| Quotes only | Banner saying these are the speech's own sentences with no AI-written summary; shown when chosen and when the app falls back automatically |
| Refused | Plain message saying why, with no timeline |
| Refused with timeline | Message first, then the neutral timeline |
| Paragraph / not found | The paragraph verbatim, or a clear "not found" |
| Too many requests (429) | "Try again in N seconds" from `Retry-After` |
| Server down / other error | What happened and a Try again button |
| Atlas not built / no match | Instructions, or "search the speeches for it anyway" |

*Content and copy*

- [x] Neutral reporting language everywhere; the fixed disclaimer on every result (*PS FR9.7*).
- [x] A provenance line on every card: "The speech's own words" or "Summary, AI-written and checked against the quote".
- [x] Refusal, prediction and English-only messages written as plain sentences that say what PolicyTrail does instead (*PS E5–E8, E19*).
- [x] Search placeholder "Search a policy theme across six budgets…" and atlas placeholder "Filter themes": general wording, no examples.

*Keyboard and accessibility* (target WCAG 2.2 AA)

- [x] Ctrl / ⌘ K opens the command palette; `/` focuses the search box; Esc closes the drawer and the palette.
- [x] Skip link, landmarks, labelled controls, a visible focus ring, focus trap and restore in the drawer, focus moved to the result heading, speech-strip beads move focus to their card heading.
- [x] `aria-live` for loading and results; 44 px targets for primary controls.
- [x] Status never shown by colour alone: text plus icon, hatch pattern and dashed bead for "No mention", a marigold edge and dot for low confidence.
- [x] `prefers-reduced-motion` removes the 3D scene, smooth scrolling and reveal animations; the page still reads in full.
- [x] Contrast checked for text on paper and ivory on the vermilion plate (5.6:1).

*Visual system and motion*

- [x] `DESIGN.md`: the "kumkum and peacock" palette (paper `#f5eee4`, ink `#1c1a2b`, kumkum `#b8321f`, marigold `#e2a43a`, peacock `#0e5c5a` for "mentioned"), self-hosted fonts (Instrument Serif, Newsreader, Schibsted Grotesk), and the editorial system for inner pages (masthead, speech strip, numbered cards, footer).
- [x] Home: giant serif wordmark overlapped by a 3D bahi-khata modelled in Blender (`ui/blender/bahi_khata.py`); on scroll the six speech sheets come out of it onto a spiral and the marigold thread draws through them, the same thread that becomes the results timeline. Progress is six dashes that fill like a loading bar. No WebGL or reduced motion → a still image of the folder.
- [x] Motion rules: expo-out easing, 150–900 ms, transform and opacity only.
- [x] Figma file "PolicyTrail design system" (colour variables, type and chip specimens, the 1440 px hero frame).

*Changes made from user review (8 December 2026)*

- [x] Removed the duplicate search box and example chips from the home hero (one "Search themes" button instead).
- [x] Removed the "Search themes / Ctrl K" button from the header.
- [x] Story progress changed from numbers 1–6 to six filling dashes.
- [x] General placeholders without examples on the search box and the atlas filter.
- [x] Browser tab icon replaced with the project logo (emblem-free version).

**Files produced:** `PRODUCT.md`, `DESIGN.md`, `ui/blender/bahi_khata.py`, `ui/public/models/bahi-khata.{glb,webp}`, `ui/public/favicon.{ico,png}`, the Figma design-system file.

**Exit criteria**

- [x] Every state in the table above has a screen and a message; mention, No mention, refusal, fake paragraph, quotes-only and the citation drawer were checked in the browser.
- [ ] The 429 and server-down screens checked in the browser. *(Covered by API tests only.)*
- [x] Search → card → citation → back works with the keyboard alone.
- [x] Works at 375 px without horizontal scrolling and at 1440 px.
- [x] With reduced motion, every page reads in full without the 3D scene.
- [ ] Three first-time users complete the search and verify flows without help (NFR9). *(Not done; shared with Phase 8.)*
- [ ] Lighthouse accessibility ≥ 90; a screen-reader pass (NVDA); Safari and Firefox checked. *(Not done.)*

---

## Phase 8 — UI

**Goal:** a first-time user gets a clear, cited timeline in one search and can check any citation against the original paragraph. Implements FR9, A6, A13, A14. *(Builds the design decided in Phase 7.)*

**Tasks**

- [x] `ui/` React + Vite app; build output copied into the FastAPI static folder and served at `/`.
- [x] Search box with example themes (Artificial Intelligence, Agriculture, Skilling); theme length limit shown. *(Built: search box with theme suggestions as you type (combobox), a visible length limit, and example chips on the empty Ask page. On the home page the hero has a single "Search themes" button that opens the Ask page; Ctrl / Cmd + K opens quick search anywhere.)*
- [x] Vertical timeline: one card per speech, date order; "No mention" cards with an expandable **Why?** (closest paragraphs, scores, confidence) (*PS A6*).
- [x] Each statement shows its quote and a citation chip `[Budget 2025-26, Para 63]`; clicking opens the full paragraph, section, Part, pages (`GET /api/paragraph/...`).
- [x] Expanded terms shown under the search box (*PS FR3.4*).
- [x] Heatmap: themes × speeches, number of relevant paragraphs (*PS FR9.3*).
- [x] Compare two themes side by side; filters for speech, Part, section (*PS A13*). *(Built: compare table and filters for speech and Part; a section filter is not built — the section is shown as a tag on each item.)*
- [x] Scheme journey view and amounts table (*PS A9, A10*). *(Built: amounts table per timeline; the scheme journey is shown as "first mentioned here / first in … / also mentioned in …" tags on each item, not as a separate view.)*
- [x] Export timeline as Markdown and PDF (browser print stylesheet) with all citations (*PS FR9.6*). *(Also: copy as Markdown.)*
- [x] Fixed disclaimer visible on every result (*PS FR9.7*).
- [x] **Citation viewer upgrade** (A17): quoted sentence highlighted inside the full paragraph; button "Open original PDF at page N" (`GET /api/source/{speech_id}/{sha256}.pdf#page=N`).
- [x] **Receipt panel** (A18): collapsible "How this answer was made" under each timeline; included in Markdown/PDF export.
- [x] **Quotes-only toggle** (A19) next to the search box; banner when the app falls back to it automatically.
- [x] **Heatmap from the atlas** (A21): loads instantly; clicking a cell runs that theme's full timeline.
- [x] **"How accurate is this?" page** (A22): metrics with 95% CIs, ablation chart, red-team pass rate, evaluated index version (`GET /api/evaluation`).
- [x] Loading state per speech card (cards appear as each speech finishes); cold-start message when the Render service is waking up. *(Built: a skeleton for the whole timeline and a "server not reachable / waking up" message; cards are not streamed one by one because the API returns the whole timeline at once.)*
- [x] Accessibility: keyboard navigation, visible focus, contrast AA, usable at 375 px width (NFR12).
- [x] Home page (added): giant serif wordmark overlapped by a 3D bahi-khata scene (react-three-fiber), scroll story through the six speeches with six filling progress dashes (gsap ScrollTrigger + Lenis); "kumkum and peacock" palette on warm paper; reduced-motion respected. Design system recorded in `DESIGN.md`; browser tab icon from the project logo.

**Files produced:** `ui/` (source), `src/policytrail/api/static/` (build output), `src/policytrail/api/main.py` routes for paragraphs and speeches.

**Exit criteria**

- [ ] Three test users who have not seen the app each get a correct timeline for a theme of their choice within one search, without help (NFR9). *(Not done yet.)*
- [x] Every citation chip opens the right paragraph (automated check over the 30 gold themes). *(Covered by the citation-validity check (642/642 paragraphs exist and contain the quote) plus API tests of `/api/paragraph`.)*
- [x] "No mention" cards always show **Why?** with at least one closest paragraph or "nothing close".
- [x] Works at 375 px and 1440 px widths; keyboard-only run through search → card → citation → back works. *(Checked in the built-in browser; citation drawer has a focus trap and Esc restores focus.)*
- [ ] Lighthouse accessibility score **≥ 90**. *(Not measured yet; Safari, Firefox and real screen readers not tested.)*

---

## Phase 9 — Testing

**Goal:** prove with numbers that PolicyTrail meets the targets in *PS §17* and that each advanced layer earns its place. Implements *PS §17* and *§21.1*.

**Tasks**

- [x] **Unit tests** — parsing, cleaning, segmentation, checks, amounts, BM25 tokenisation, RRF, threshold logic, word filter, guard rules, manifest and change detection (fake HTTP).
- [x] **Integration tests** — full pipeline for 5 fixed themes with Groq **mocked** (recorded responses), asserting the mentioned / not-mentioned decision per speech. *(Built as scripted fake Groq transports in `tests/test_timeline.py` and `tests/test_retrieval.py`, plus real-data decision tests in `tests/test_phase3_real.py`.)*
- [ ] **Evaluation run** `policytrail eval` — all metrics of *PS §17.2*, out-of-fold over all 30 themes, with bootstrap 95% CIs and live Groq; results to `eval/report.md` and `eval/results/*.json` (also feeds the evaluation page). *(Partly: `policytrail eval-retrieval` and `policytrail eval-guardrails` write `eval/retrieval_report.md`, `eval/guardrail_report.md` and `eval/results/{retrieval,guardrails}.json`; a one-off live run wrote `eval/results/live_llm.json`. The single `policytrail eval` command is still a placeholder and `eval/report.md` does not exist.)*
- [ ] **Ablation** — variants A–F of *PS §17.3* plus **A19 quotes-only** and **F without absence audit**; table + bar chart with CIs; McNemar's test between consecutive variants. *(Partly: variants A–E with McNemar in `eval/retrieval_report.md` and on the accuracy page; F, quotes-only and no-audit variants not run.)*
- [ ] **Property-based tests** (`hypothesis`): segmentation never loses or duplicates text; RRF is order-independent of input lists and stable on ties; absence audit never misses a planted whole-word term. *(Not done: `hypothesis` is installed but no property-based tests exist.)*
- [ ] **Snapshot tests**: timeline JSON for 5 fixed themes with mocked Groq stored as golden files; any diff must be reviewed. *(Not done.)*
- [ ] **Dependency audit**: `pip-audit` in CI with no high-severity findings. *(Not done: no CI yet.)*
- [x] **Red-team** — full run of `eval/redteam.yaml`. *(49 questions, rules-only and live Groq.)*
- [ ] **Regression gate script** — compares a new evaluation with the last published one; fails if any metric drops by more than 2 points (used by the monthly workflow in Phase 10). *(Not done: `scripts/regression_gate.py` does not exist.)*
- [ ] **Performance** — 20 timelines: median and 95th-percentile latency; Groq calls per timeline; memory peak. *(Partly: retrieval latency over 6 themes (mean 2.5 s), live timeline latency over 30 themes (mean 52 s, max 117 s, no percentiles), memory peak 398 MB in `eval/memory_report.md`.)*
- [ ] **Sync dry run** against the live site from a GitHub Actions runner (checks the site does not refuse that network; *PS §25 F7*). *(Not done; a dry run from the laptop works: 6 unchanged, 0 new, 0 updated.)*
- [x] Coverage report. *(Measured during Phases 1–3: 91–92%; not re-measured since the online modules were added.)*

**Files produced:** `tests/**` (310 tests), `eval/retrieval_report.md`, `eval/guardrail_report.md`, `eval/memory_report.md`, `eval/results/`. *(Planned but not produced: `eval/report.md`, `scripts/regression_gate.py`.)*

**Exit criteria**

- [x] All unit and integration tests pass. *(310 pass, ruff clean. Stop the server first: embedded Qdrant allows one process at a time.)*
- [ ] Line coverage **≥ 80%** for `ingest/`, `index/`, `online/`, `sync/`. *(Not re-measured for `online/`.)*
- [x] Every metric in *PS §17.2* meets its target, or the report states the gap and the reason. *(Gaps stated in `eval/retrieval_report.md` and in this file: "No mention" precision, live latency, faithfulness judge, scheme and amount checks, second labeler.)*
- [ ] Ablation shows each layer's effect; the full system (F) is best or equal on year-level accuracy and "No mention" precision/recall. *(Variant C (hybrid) has the highest paragraph recall@8 (0.997); E is 0.962. F was not run.)*
- [ ] Latency: median **< 15 s**, 95th percentile **< 25 s** (NFR4). *(Missed on the Groq free tier; see Phase 5.)*
- [ ] The regression gate script correctly fails on a deliberately broken build (e.g. threshold set to 0). *(Script not built.)*

---

## Phase 10 — Deploy on Render

> **Status (8 December 2026): not started**, except `GET /api/health`. The app runs locally with one command (`.venv\Scripts\python.exe -m policytrail.cli serve --port 8000`), FastAPI serves the API and the built UI, and the source is on GitHub. `policytrail sync` (the command the monthly workflow will run) is built and tested.

**Goal:** PolicyTrail live on a public Render URL, updating itself every month: GitHub Actions checks the budget site on a fixed date, ingests anything new, runs the quality gate and publishes by committing, which redeploys Render automatically. Implements *ARCH §4–6* and *§11* on the free stack.

**Tasks**

*Container*

- [ ] Multi-stage `Dockerfile`: stage 1 builds the UI (Node); stage 2 Python slim with app, UI build, `data/indexes/<ACTIVE version>` and the fastembed model files **downloaded at build time** (so start-up needs no download).
- [ ] Start command: `uvicorn policytrail.api.main:app --host 0.0.0.0 --port $PORT`.
- [x] `GET /api/health`: active index version, speeches in window, last sync run (read from `data/sync_runs.jsonl`). *(Built early, in Phase 5/8.)*

*Render (free web service)*

- [ ] `render.yaml` (Blueprint): one web service, runtime Docker, plan `free`, health check path `/api/health`, auto-deploy on push to `main`.
- [ ] Environment variable `GROQ_API_KEY` set in the Render dashboard (never in the repo).
- [ ] Note in the UI and README: the free service sleeps after 15 minutes without traffic and takes up to about a minute to wake.

*Monthly sync (GitHub Actions)*

- [ ] `.github/workflows/monthly-sync.yml`:
  - `schedule: cron: "30 20 4 * *"` — 20:30 UTC on the 4th = **02:00 IST on the 5th** (*ARCH §4.1*), plus `workflow_dispatch` for manual runs.
  - Steps: checkout → set up Python → `policytrail sync` → if new/updated: `policytrail ingest` → `policytrail index --no-publish` → `policytrail eval --gate` (regression gate) → if passed: publish (update `ACTIVE`) → commit `data/` changes to `main`.
  - **Always** append the run summary to `data/sync_runs.jsonl` and commit it, even when nothing changed. This keeps a visible history and keeps the repository active (GitHub disables scheduled workflows in public repositories after 60 days without activity).
  - `GROQ_API_KEY` as a repository secret (needed for evaluation and scheme extraction).
  - On failure or a held gate: the workflow fails visibly and opens a GitHub issue with the run summary.
- [ ] If the site refuses GitHub's runners (HTTP 403): the workflow reports it; an admin downloads the PDF into `data/inbox/` and pushes; the next run picks it up (*ARCH §4.7*).

*Release*

- [ ] Rollback procedure in README: revert the publishing commit → Render redeploys the previous index.
- [ ] Final README: live URL, how the monthly update works, how to run locally, architecture links, evaluation summary.
- [ ] `docs/data_card.md` (D12): sources and verified URLs, PDF hashes, processing steps, known limits (English only, speeches only, no outcomes), models and licences.
- [ ] `docs/demo.md` (D14): 5-minute demo path — "Artificial Intelligence" (No-mention years + Why? + absence audit), "Skilling" (vocabulary across years), a judgement question (refusal + timeline), a citation opened in the official PDF, the receipt, quotes-only mode, the evaluation page — plus likely viva questions with answers. Plan B: run locally with `docker compose up` if Render is asleep or over its limits.

**Files produced:** `Dockerfile`, `render.yaml`, `.github/workflows/monthly-sync.yml`, `.github/workflows/tests.yml` (tests on every push), README updates.

The monthly update on the free stack:

```mermaid
flowchart TD
    T["GitHub Actions cron<br/>5th of month, 02:00 IST"] --> S["policytrail sync<br/>discover, HEAD, SHA-256"]
    S --> C{"New or updated<br/>speech?"}
    C -->|"no"| LOG["Append run summary<br/>to sync_runs.jsonl"]
    C -->|"yes"| I["policytrail ingest<br/>clean, chunk, checks"]
    I --> X["policytrail index --no-publish<br/>incremental embeddings, BM25"]
    X --> G{"Regression gate<br/>metrics within 2 points?"}
    G -->|"no"| ISSUE["Workflow fails<br/>open GitHub issue,<br/>live version unchanged"]
    G -->|"yes"| PUB["Publish<br/>update ACTIVE"]
    PUB --> LOG
    LOG --> COMMIT["Commit data changes<br/>to main"]
    COMMIT --> DEP{"Index changed?"}
    DEP -->|"yes"| RD["Render auto-deploys<br/>new image with new index"]
    DEP -->|"no, log only"| RD2["Render redeploys<br/>same index, harmless"]
    RD --> H["Health check passes<br/>traffic switches to new version"]
```

> If redeploying on log-only commits is unwanted, add a Render build filter so that changes to `data/sync_runs.jsonl` alone do not trigger a deploy.

**Exit criteria**

- [ ] The public Render URL serves the UI; `/api/health` shows the active index version and the last sync run.
- [ ] A full timeline works on the deployed service; median latency after warm-up **< 15 s**.
- [ ] A manual `workflow_dispatch` run of the monthly sync completes, appends to `sync_runs.jsonl`, and commits.
- [ ] **Update drill:** replace one stored PDF's manifest hash with a fake value → the workflow detects an "updated" speech, re-ingests only that speech, passes the gate, commits, and Render redeploys with a new `index_version`.
- [ ] **Rollback drill:** reverting the publishing commit restores the previous `index_version` on the live service.
- [ ] No secret in the repository, image or logs.
- [ ] The scheduled run fires on its own at least once (or the cron expression is verified with a test schedule a few minutes ahead, then restored).

---

## Feature coverage by phase

Status as of 8 December 2026: ✅ done · 🟡 partly done or built differently · ⬜ not done.

| Feature (*PS §14*) | Phase | Status |
|---|---:|---|
| C1 Paragraph-level ingestion | 1–2 | ✅ 912 paragraphs, counts equal the last printed number |
| C2 Embedding index + baseline generation | 3, 5 | ✅ |
| C3 Per-speech retrieval | 4 | ✅ |
| C4 "No mention" | 4 | ✅ |
| C5 Citations | 5 | ✅ |
| C6 Neutral template + refusal | 5, 6 | ✅ |
| C7 Simple timeline UI | 7, 8 | ✅ |
| UX: flows, states, copy, keyboard, accessibility (*PS FR9, NFR9, NFR12*) | 7 | 🟡 designed and built; user test, Lighthouse and screen reader pending |
| A1 Hybrid retrieval | 3–4 | ✅ BM25 + Qdrant, RRF k = 60 |
| A2 Contextual chunks | 2 | ✅ |
| A3 Query expansion | 4 | ✅ 30-theme dictionary + Groq |
| A4 Re-ranking | 4 | ✅ ms-marco-MiniLM-L-6-v2 + lexical bonus |
| A5 Calibrated gate + confidence | 4 | ✅ T = 6.43, band 4.43–6.43, Groq yes/no in the band |
| A6 Explainable "No mention" | 4, 8 | ✅ |
| A7 Quote-first + claim verification | 5, 6 | 🟡 LLM checker + deterministic checks, no NLI model; faithfulness judge not measured |
| A8 Three-layer neutrality guardrail | 6 | ✅ |
| A9 Scheme knowledge graph | 5, 8 | 🟡 deterministic aliases (not Groq); tags, no separate journey view; manual check pending |
| A10 Amount extraction | 2, 8 | 🟡 built; accuracy sample not checked by hand |
| A11 Wording-change tracker | 5, 8 | ✅ matched terms per speech |
| A12 Query planner | 5 | ✅ rules first, Groq for sentences |
| A13 Filters | 8 | 🟡 speech and Part; no section filter |
| A14 Visuals | 8 | ✅ timeline, atlas heatmap, amounts table, coverage line, 3D home |
| A15 Evaluation + ablation | 4, 9 | 🟡 A–E done; F and `policytrail eval` not done |
| A16 Absence audit | 4 | ✅ |
| A17 PDF deep links + quote highlight | 8 | ✅ |
| A18 Answer provenance (receipt) | 5, 8 | ✅ |
| A19 Quotes-only mode | 5, 8 | ✅ toggle + automatic fallback |
| A20 Independent verifier | 6 | ✅ gpt-oss-120b generator, qwen3.8-27b checker |
| A21 Theme atlas | 5, 8 | ✅ |
| A22 Public evaluation page | 8, 9 | ✅ "How accurate" page |
| Statistical evaluation (*PS §17.5*) | 4, 9 | 🟡 CIs + McNemar done; second labeler (kappa) pending |
| Monthly scheduled update (*ARCH §4*) | 1, 10 | 🟡 `policytrail sync` built; GitHub Actions schedule not set up |
| Index versioning and rollback (*ARCH §6*) | 3, 10 | ✅ local (`ACTIVE`, keep 3, `--rollback`); deploy-based publish not set up |
| Rate limiting (*PS E24*) | 6 | ✅ 10 new timelines / minute / client |
| Groq quota fail-fast (*PS E22*) | 5 | ✅ |
| Prediction, off-topic and non-English questions (*PS E8, E19, E20*) | 6 | ✅ |
| Docker / Render / CI (*PS D11, §21.2*) | 10 | ⬜ |
| Stretch S4 semantic cache | After 10 | 🟡 exact-match answer cache + Groq response cache |
| Stretch S6 public API | After 10 | ✅ `POST /api/timeline` |
| Stretch S7 export and share | After 10 | 🟡 Markdown, copy, print / PDF; no CSV or share links |
| Stretch S1, S2, S3, S5, S8 | After 10 | ⬜ |

---

## Open items to confirm

| Item | Why it matters | When | Status (8 Dec 2026) |
|---|---|---|---|
| Exact live Groq model names and this account's rate limits | Groq retires models; limits are per model and per organisation and decide how many timelines per minute are possible | Phase 0 | ✅ Generator `openai/gpt-oss-120b`, checker `qwen/qwen3.8-27b`; free tier about 8,000 tokens/min and 200,000 tokens/day per model, which is why live timelines are slow and the fail-fast fallback exists |
| Render free instance memory | Third-party sources say 512 MB; not confirmed from Render's own docs. Phase 3 measures the app's memory against it | Phase 3 / 10 | 🟡 App measured at 398 MB peak (budget 400 MB); Render's limit still to confirm in Phase 10 |
| Whether indiabudget.gov.in serves GitHub Actions runners | The site sometimes refuses automated clients (HTTP 403) | Phase 9 | ⬜ Works from the laptop; runner not tested |
| Qdrant embedded mode on the free instance | Expected to be fine for ~900 vectors; switch to Qdrant Cloud only if needed (note: its free clusters are suspended after a week without use) | Phase 3 | ✅ Works locally for 912 vectors; only one process can open it at a time (stop the server before tests) |
| Repository visibility (public / private) | GitHub Actions minutes and the 60-day inactivity rule differ | Phase 0 | ✅ Repository on GitHub (`nikileshs194-hash/PolicyTrail`) |
