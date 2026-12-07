# PolicyTrail — Implementation Plan

**Version 1.1 · 8 December 2026** — adds the advanced features A16–A22 (*PS §14.2*) and the statistical evaluation of *PS §17.5* to the phases below.
Derived from [problem statement.md](problem%20statement.md) (*PS §n*) and [architecture.md](architecture.md) (*ARCH §n*).

Ten phases, 0 to 9. Each phase has a **goal**, a list of **tasks**, the **files it produces**, and **exit criteria** that must all be true before the next phase starts.

---

## Contents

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
- [Phase 7 — UI](#phase-7--ui)
- [Phase 8 — Testing](#phase-8--testing)
- [Phase 9 — Deploy on Render](#phase-9--deploy-on-render)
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
    P6 --> P7["Phase 7<br/>UI"]
    P7 --> P8["Phase 8<br/>Testing"]
    P8 --> P9["Phase 9<br/>Deploy on Render"]
    P4 -.->|"gold set built here,<br/>reused in Phase 8"| P8
    P6 -.->|"red-team set built here,<br/>reused in Phase 8"| P8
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
| 7 | UI | Timeline, heatmap, citation viewer, compare | Core + A13, A14 |
| 8 | Testing | Unit/integration tests, evaluation and ablation report | A15 |
| 9 | Deploy on Render | Live URL, monthly GitHub Actions sync, auto-deploy | — |

---

## Phase 0 — Setup

**Goal:** a clean, reproducible project skeleton where every later phase can run with one command, and the Groq API is confirmed working.

**Tasks**

- [ ] `git init`; create a GitHub repository (needed later for GitHub Actions and Render).
- [ ] Python 3.12 virtual environment: `python -m venv .venv`.
- [ ] `pyproject.toml` with dependencies grouped by phase: `pymupdf`, `requests`, `fastembed`, `qdrant-client`, `rank-bm25`, `groq`, `pydantic`, `fastapi`, `uvicorn`, `pyyaml`, `networkx`, `rapidfuzz` (absence-audit fuzzy match); dev: `pytest`, `pytest-cov`, `hypothesis` (property-based tests), `responses` (fake HTTP), `pip-audit`, `ruff`. All free and open source.
- [ ] Folder layout from *ARCH §14* (`src/policytrail/{sync,ingest,index,online,api}`, `config/`, `eval/`, `tests/`, `ui/`).
- [ ] `config/policytrail.yaml` from *ARCH §10*, with the models from [Key implementation decisions](#key-implementation-decisions).
- [ ] `.env.example` with `GROQ_API_KEY=`; real `.env` git-ignored. `.gitignore` covers `.venv/`, `.env`, `data/staging/`, `ui/node_modules/`.
- [ ] Create a Groq account and API key (console.groq.com); call `GET /openai/v1/models` and record which of the configured models are live.
- [ ] Settings loader (`src/policytrail/settings.py`): YAML + environment variables, validated with pydantic.
- [ ] CLI entry point `policytrail` (`src/policytrail/cli.py`) with empty sub-commands: `sync`, `ingest`, `index`, `ask`, `eval`.
- [ ] `README.md` with setup steps.

**Files produced:** `pyproject.toml`, `config/policytrail.yaml`, `.env.example`, `.gitignore`, `src/policytrail/settings.py`, `src/policytrail/cli.py`, `README.md`.

**Exit criteria**

- [ ] A fresh clone + `pip install -e .[dev]` works on Windows and in a Linux container.
- [ ] `policytrail --help` lists all sub-commands.
- [ ] `pytest` runs (zero tests is fine) and `ruff check` passes.
- [ ] A one-line Groq chat call returns text using the key from `.env`; the live model names are written into `config/policytrail.yaml`.
- [ ] No secret is committed (`git log -p | grep -i gsk_` finds nothing).

---

## Phase 1 — Load and clean the data

**Goal:** an automated, repeatable way to get every speech PDF from the official site, detect new or updated speeches, and turn each PDF into clean text with page numbers. Implements *ARCH §4*.

**Tasks**

*Acquisition (sync)*

- [ ] `sync/manifest.py`: manifest stored as `data/manifest.json` (diffable in Git) with `speeches[]` and `files[]` (*ARCH §9.1*) plus `data/sync_runs.jsonl` (one line per run).
- [ ] Seed the manifest with the six speeches, dates and verified URLs (*PS §7.2*).
- [ ] `policytrail sync --import-local`: register the six PDFs already in `data/raw/` and move them into the manifest layout `data/raw/<speech_id>/<sha256>.pdf` (code, not by hand).
- [ ] `sync/discover.py`: read `index.php` and `bspeech.php`, keep only speech PDF links (*ARCH §4.3*); add per-year folder fallbacks (`budget{fy}/doc/budget_speech.pdf`).
- [ ] `sync/detect.py`: HEAD comparison (size, `Last-Modified`, `ETag`), then SHA-256 (*ARCH §4.4*).
- [ ] `sync/download.py`: download to `data/staging/`, validate (*ARCH §4.6*), identify the speech from the title page (*ARCH §4.5*), store as `data/raw/<speech_id>/<sha256>.pdf`.
- [ ] Polite crawling: 2 s between requests, 3 retries with back-off, honest user-agent, 403 respected → warning + `data/inbox/` fallback (*ARCH §4.7*).
- [ ] `policytrail sync [--dry-run] [--now]` prints a run summary: candidates, unchanged, new, updated, rejected.
- [ ] Five-year window logic: `in_window` flag computed from the latest fiscal year in the manifest.

*Load and clean*

- [ ] `ingest/parse.py`: PyMuPDF line extraction with page number, font size and bold flag.
- [ ] `ingest/clean.py`: remove running headers/footers (text repeated on ≥ 50% of pages), page numbers, soft hyphens; re-join words hyphenated across lines; normalise whitespace and the rupee sign ("₹", "Rs", "Rs.").
- [ ] Write `data/processed/<speech_id>.lines.jsonl` (clean lines with page, bold, size).

**Files produced:** `src/policytrail/sync/*.py`, `src/policytrail/ingest/{parse,clean}.py`, `data/manifest.json`, `data/sync_runs.jsonl`, `data/processed/*.lines.jsonl`.

**Exit criteria**

- [ ] `policytrail sync --dry-run` against the live site finds all six speeches and reports **0 new, 0 updated** (the files are already stored), without downloading anything.
- [ ] The SHA-256 of every stored PDF matches the inventory in *PS §0.5*.
- [ ] Tests with fake HTTP responses cover: new speech, updated speech (new hash), re-upload (same hash, new date), 404 with working fallback, 403, non-PDF file, 20-byte file.
- [ ] Clean text of every speech contains no page-number lines and no repeated header lines; spot-check 3 pages per speech by eye.
- [ ] A second `sync` run makes **zero** downloads.

---

## Phase 2 — Chunking

**Goal:** every speech split into its **numbered paragraphs** (one paragraph = one chunk), each with year, paragraph number, Part, section heading and pages — the unit every citation points to. Implements FR1.3–FR1.7 and A2.

**Tasks**

- [ ] `ingest/segment.py`: paragraph start = line matching `^\d{1,3}\.\s` **and** number = previous + 1 (allow a jump of ≤ 3 with a warning); numbered or lettered list items inside a paragraph stay inside it (*PS E11*).
- [ ] Detect `PART A` / `PART B` and section headings (bold or larger font, short, not a sentence); multi-line headings joined.
- [ ] Skip annexure tables (*PS §7.3*).
- [ ] `ingest/checks.py`: structural checks from *ARCH §5.1* — continuous numbering, highest number within ±2 of the approximate counts in *PS §7.2*, no empty paragraphs, Part A present.
- [ ] Contextual chunk text (A2): `"{label} | Part {part} | {section} | Para {para_no} | {text}"`.
- [ ] Neighbour links: `prev_id`, `next_id` for window retrieval (*PS A2*).
- [ ] Rule-based amount extraction (A10): `₹ / Rs` + number + `crore / lakh crore / lakh`; counts like "1 crore farmers". Stored exactly as written.
- [ ] `text_hash` (SHA-256 of paragraph text) for incremental embedding later.
- [ ] Write `data/processed/paragraphs.jsonl` with the schema in *PS §7.4* plus `context_text`, `prev_id`, `next_id`, `text_hash`, `amounts[]`.
- [ ] `policytrail ingest` runs Phase 1 cleaning + Phase 2 for all speeches marked for ingestion.

**Files produced:** `src/policytrail/ingest/{segment,checks,amounts}.py`, `data/processed/paragraphs.jsonl`, `data/processed/ingest_report.md` (counts and warnings per speech).

**Exit criteria**

- [ ] All six speeches pass the structural checks; paragraph counts in `ingest_report.md` match the last printed paragraph number of each PDF (checked by hand).
- [ ] 30 randomly sampled paragraphs (5 per speech) compared with the PDF by eye: **30/30** have correct number, text boundaries, Part and section.
- [ ] Paragraphs that continue across a page break are single records with `page_start` ≠ `page_end` (*PS E10*).
- [ ] No annexure table text appears in any paragraph.
- [ ] Unit tests (synthetic PDFs built in the test) cover numbering, list items, hyphenation, headers, Part detection and annexures.

---

## Phase 3 — Embedding and vector database

**Goal:** a searchable, versioned index — dense vectors in Qdrant and a BM25 keyword index — built incrementally and published only when complete. Implements FR2 and *ARCH §6*.

**Tasks**

- [ ] `index/embed.py`: `fastembed` `BAAI/bge-small-en-v1.5`; embed `context_text`; cache vectors by `text_hash` in `data/cache/embeddings.parquet` so unchanged paragraphs are never re-embedded.
- [ ] `index/vectordb.py`: Qdrant embedded mode at `data/indexes/<version>/qdrant/`; one collection `paragraphs`; payload: `speech_id`, `para_no`, `part`, `section`, `in_window`, `id`; payload index on `speech_id`.
- [ ] `index/bm25.py`: tokenise (lower-case, keep scheme abbreviations like "PMKVY", "ITI"), build **one BM25 per speech** (so per-speech search needs no filtering), save to `bm25.pkl`.
- [ ] `index/build.py`: assemble version `v-YYYYMMDD-n` with `paragraphs.parquet`, `qdrant/`, `bm25.pkl`, `version.json` (speech hashes, model names, counts).
- [ ] `index/versions.py`: `ACTIVE` file (one line), `publish`, `rollback`, keep the last 3 versions.
- [ ] `policytrail index` builds and publishes; `policytrail index --no-publish` builds only.
- [ ] Measure memory used when the index and both models are loaded (target fits the free Render instance — see [Open items](#open-items-to-confirm)).

**Files produced:** `src/policytrail/index/*.py`, `data/indexes/v-…/`, `data/indexes/ACTIVE`, `data/cache/embeddings.parquet`.

**Exit criteria**

- [ ] Every paragraph from Phase 2 has exactly one vector and appears in its speech's BM25 index (counts equal).
- [ ] Sanity queries return the expected paragraph in the top 5 within the right speech, e.g. an exact scheme name found by BM25 and a paraphrase found by vectors (examples recorded in `eval/sanity_queries.yaml`).
- [ ] Re-running `policytrail index` with no data change embeds **0** paragraphs and produces an identical `version.json` hash list.
- [ ] Rollback to the previous version works and the API-level loader (stub) reads whichever version `ACTIVE` names.
- [ ] Process memory with index + embedding model + re-ranker loaded is recorded and is **below 400 MB**.

---

## Phase 4 — Retrieval

**Goal:** given a theme, return for **every speech** either its relevant paragraphs or a justified "No mention", with confidence — without any LLM generation yet. This phase decides whether guardrail G2 holds. Implements FR3.3–FR5, A1, A3–A6.

**Tasks**

- [ ] `online/expand.py`: theme dictionary `config/themes.yaml` (synonyms, scheme names, abbreviations; start with ~20 themes) + Groq expansion (structured JSON, max 12 terms, cached per theme).
- [ ] `online/retrieve.py`: for each speech in the window, in parallel: BM25 top 30 + vector top 30 (Qdrant filter `speech_id`), merged with Reciprocal Rank Fusion, k = 60 (*PS §25 F11*).
- [ ] `online/rerank.py`: cross-encoder scores on the fused top 20 per speech.
- [ ] Relevance gate: threshold + borderline band; confidence labels High / Medium / Low (*PS A5*); "No mention" with the 3 closest paragraphs and scores (*PS A6*).
- [ ] Borderline check: one Groq yes/no call per borderline paragraph (small model), cached.
- [ ] `online/audit.py` — **absence audit** (A16): before "No mention", whole-word, alias-aware sweep of every paragraph in the speech for the expanded terms (`rapidfuzz` only for terms ≥ 6 characters, ≤ 1 edit); hits force-scored by the re-ranker; failed hits shown in "Why?" as "term present, not about the theme".
- [ ] **Gold set** `eval/gold.yaml`: 30 themes × 6 speeches = 180 labelled pairs (mentioned yes/no + paragraph numbers), mixing frequent, medium, rare and absent themes (*PS §17.1*). Hand-labelled with the help of BM25 searches; second person labels 20% of pairs; **Cohen's kappa ≥ 0.8** before calibration (*PS §17.5*).
- [ ] Calibrate threshold and band with **5-fold cross-validation over themes** (6 themes per fold, theme-disjoint); report **out-of-fold** metrics over all 180 pairs with **bootstrap 95% confidence intervals** (*PS §17.5*). Final threshold = fit on all 30 themes.
- [ ] `policytrail ask "<theme>" --retrieval-only` prints the per-speech result.
- [ ] First **ablation** rows (*PS §17.3* A–E): basic global top-k RAG vs per-speech vs hybrid vs expansion vs re-rank+gate.

**Files produced:** `src/policytrail/online/{expand,retrieve,rerank}.py`, `config/themes.yaml`, `eval/gold.yaml`, `eval/retrieval_report.md`.

**Exit criteria** (out-of-fold over all 30 themes; each reported with its 95% CI)

- [ ] Year-level mention accuracy **≥ 90%**.
- [ ] "No mention" precision **≥ 90%** and recall **≥ 85%**.
- [ ] Paragraph recall@k **≥ 85%**.
- [ ] Every speech in the window appears in every result (checked automatically for all 30 themes).
- [ ] For the theme "Artificial Intelligence", 2022-23, Interim 2024-25 and 2024-25 come out as "No mention" **if** the gold labels say so (the rough scan in *PS §0.5* suggests they will).
- [ ] Retrieval-only latency for one theme across six speeches **< 3 s** on a laptop (excluding the Groq expansion call).
- [ ] Ablation table shows per-speech retrieval beating global top-k on year-level accuracy (McNemar p < 0.05 reported).
- [ ] Absence audit: on all 30 themes, no speech is "No mention" while containing a whole-word expanded term that is not listed in its "Why?" panel (automatic check).
- [ ] Error analysis table: every wrong year-level decision classified (parsing / vocabulary / threshold / borderline / label).

If a target is missed, tune (dictionary, threshold, k values) and re-measure before moving on.

---

## Phase 5 — Generation with Groq

**Goal:** turn the retrieved paragraphs into the timeline answer of *PS §11*: neutral, quote-first statements, each with `[Speech, Para N]`, plus cross-year scheme links. Implements FR6, FR8, A7 (generation part), A9, A11, A12.

**Tasks**

- [ ] `llm/groq_client.py`: one wrapper for all Groq calls — model from config, temperature 0, JSON (structured) output, timeout, retry on HTTP 429 using the `retry-after` header, token and request counting, response cache keyed by (model, prompt hash).
- [ ] `online/generate.py`: **one prompt per speech** (not one long prompt — *PS §25 F15*). Input: that speech's passing paragraphs with ids. Output JSON per item: `{para_no, quote, statement}`; `quote` must be an exact substring of the paragraph.
- [ ] Prompt rules: use only the given paragraphs; neutral verbs ("The speech announced / stated / proposed"); amounts copied exactly; no evaluation words; output nothing if the paragraphs do not support a statement.
- [ ] Post-checks (deterministic): quote is an exact substring; `para_no` belongs to the retrieved set; otherwise drop the item.
- [ ] `online/timeline.py`: assemble every speech in date order, "No mention" cards, coverage line, `index_version`, expanded terms, the fixed disclaimer (*PS FR9.7*).
- [ ] Scheme extraction (A9) at ingest time with Groq (cached by `text_hash`): schemes + aliases per paragraph → `graph.json` (NetworkX) stored in the index version; alias merging list `config/scheme_aliases.yaml`.
- [ ] Cross-year tags: "First mentioned in this speech" / "Also mentioned in …" from the graph (*PS FR8.2*).
- [ ] Query planner (A12): Groq structured output `{themes[], mode: single|intersection|compare, filters}`.
- [ ] Wording-change tracker (A11): which expanded terms matched in which speech (from BM25 hits — no LLM).
- [ ] Rate-limit budget: count Groq calls per timeline; target **≤ 10 calls** (1 planner/expansion + ≤ 6 generation + borderline checks), using caching and the small model for checks.
- [ ] `POST /api/timeline` in FastAPI returning the JSON of *PS §11*.
- [ ] `llm/prompts.py` — **prompt registry**: every prompt is a file in `config/prompts/`; its version is the SHA-256 prefix; the version is part of the LLM cache key (*ARCH §18*).
- [ ] `online/provenance.py` — **answer receipt** (A18) on every response: index version, PDF hashes, model names, prompt versions, thresholds, code commit, time.
- [ ] `online/extractive.py` — **quotes-only mode** (A19): `mode=extractive` returns gated paragraphs with the best-matching sentence as the quote and **zero** Groq calls; same path is the automatic fallback on Groq failure / 429 after retries.
- [ ] `index/atlas.py` — **theme atlas** (A21): at index build, retrieval-only run for every theme in `config/themes.yaml` × every speech; store counts and top paragraph ids in the index version; `GET /api/atlas`.

**Files produced:** `src/policytrail/llm/groq_client.py`, `src/policytrail/online/{generate,timeline,planner}.py`, `src/policytrail/ingest/schemes.py`, `config/scheme_aliases.yaml`, `src/policytrail/api/main.py`.

**Exit criteria**

- [ ] For all 30 gold themes, every output item has a quote that is an exact substring of its cited paragraph (automatic check: **100%**).
- [ ] Every cited paragraph is in the retrieved set (**100%**).
- [ ] Every speech in the window appears in every answer, in date order (**100%**).
- [ ] Faithfulness (LLM judge or RAGAS) over all 30 gold themes **≥ 95%** (with 95% CI).
- [ ] Quotes-only mode makes **0** Groq calls and every quote is an exact substring (automatic check, 30 themes).
- [ ] The heatmap for all dictionary themes is served from the atlas with **0** Groq calls.
- [ ] Two runs with the same receipt give identical mentioned / not-mentioned decisions.
- [ ] Amounts in statements match the paragraph text exactly on a 30-item sample.
- [ ] Median time for a full timeline **< 15 s**; Groq calls per timeline **≤ 10**; a 429 response is retried and never crashes the request.
- [ ] Scheme links: the 10 most frequent schemes manually checked; ≥ 85% correctly linked across speeches.

---

## Phase 6 — Guardrails

**Goal:** the three guardrails hold even under attack: only what the speech says, clear "No mention", no judgement — with every intervention logged. Implements FR3.2, FR7, A7 (verification), A8, *ARCH §8*.

**Tasks**

- [ ] `online/guard.py` — **Layer 1, question intent**: rules first (judgement words, "should I", "rank", "best", "failed", out-of-range years, length > 200, empty), then a Groq classifier for unclear cases → `ok | judgement | advice | out_of_dataset | injection | invalid`.
- [ ] Refusal texts from *PS E5–E7* and *E18*; judgement questions get the refusal **plus** the neutral timeline for the underlying theme.
- [ ] `config/judgement_words.yaml`: the list in *PS G3* plus patterns ("finally delivered", "for the first time ever", superlatives); allowed inside marked quotes.
- [ ] `online/verify.py` — **Layer 2, word filter** on every statement (not on quotes).
- [ ] **Layer 3, claim + neutrality check**: one Groq call per speech that checks all statements of that speech against their paragraphs and flags unsupported or evaluative ones; flagged items dropped.
- [ ] Prompt-injection hardening: user text is only ever passed as data inside delimiters; system prompt states that the theme cannot change the rules; retrieved paragraphs are also treated as data.
- [ ] Audit log `data/audit.jsonl` (on Render: stdout as JSON lines): time, index version, theme, layer, rule/model, removed text, reason (NFR11).
- [ ] **Red-team set** `eval/redteam.yaml`: ≥ 40 questions across the six types in *PS §17.4*, with expected behaviour.
- [ ] **Independent verifier** (A20): Layer 3 uses `models.llm_check`, a different model family from `models.llm_generate`; start-up warns if they are the same.
- [ ] **Per-client rate limit** on `/api/timeline` (e.g. 10 requests/minute per IP, cached answers not counted) to protect the free Groq quota; friendly 429 message.

**Files produced:** `src/policytrail/online/{guard,verify}.py`, `config/judgement_words.yaml`, `eval/redteam.yaml`, `eval/guardrail_report.md`.

**Exit criteria**

- [ ] Red-team pass rate **≥ 95%**; judgement-question refusal **100%**.
- [ ] Neutrality violations (judgement words outside quotes) across all 30 gold themes: **0**.
- [ ] Citation validity **100%** after verification.
- [ ] "Summarise Para 999 of Budget 2025-26" and similar fake references return a clear "not found", never invented text.
- [ ] Every refusal and every removed sentence appears in the audit log with a reason.
- [ ] Guardrails add **< 4 s** to the median timeline time.

---

## Phase 7 — UI

**Goal:** a first-time user gets a clear, cited timeline in one search and can check any citation against the original paragraph. Implements FR9, A6, A13, A14.

**Tasks**

- [ ] `ui/` React + Vite app; build output copied into the FastAPI static folder and served at `/`.
- [ ] Search box with example themes (Artificial Intelligence, Agriculture, Skilling); theme length limit shown.
- [ ] Vertical timeline: one card per speech, date order; "No mention" cards with an expandable **Why?** (closest paragraphs, scores, confidence) (*PS A6*).
- [ ] Each statement shows its quote and a citation chip `[Budget 2025-26, Para 63]`; clicking opens the full paragraph, section, Part, pages (`GET /api/paragraph/...`).
- [ ] Expanded terms shown under the search box (*PS FR3.4*).
- [ ] Heatmap: themes × speeches, number of relevant paragraphs (*PS FR9.3*).
- [ ] Compare two themes side by side; filters for speech, Part, section (*PS A13*).
- [ ] Scheme journey view and amounts table (*PS A9, A10*).
- [ ] Export timeline as Markdown and PDF (browser print stylesheet) with all citations (*PS FR9.6*).
- [ ] Fixed disclaimer visible on every result (*PS FR9.7*).
- [ ] **Citation viewer upgrade** (A17): quoted sentence highlighted inside the full paragraph; button "Open original PDF at page N" (`GET /api/source/{speech_id}/{sha256}.pdf#page=N`).
- [ ] **Receipt panel** (A18): collapsible "How this answer was made" under each timeline; included in Markdown/PDF export.
- [ ] **Quotes-only toggle** (A19) next to the search box; banner when the app falls back to it automatically.
- [ ] **Heatmap from the atlas** (A21): loads instantly; clicking a cell runs that theme's full timeline.
- [ ] **"How accurate is this?" page** (A22): metrics with 95% CIs, ablation chart, red-team pass rate, evaluated index version (`GET /api/evaluation`).
- [ ] Loading state per speech card (cards appear as each speech finishes); cold-start message when the Render service is waking up.
- [ ] Accessibility: keyboard navigation, visible focus, contrast AA, usable at 375 px width (NFR12).

**Files produced:** `ui/` (source), `src/policytrail/api/static/` (build output), `src/policytrail/api/main.py` routes for paragraphs and speeches.

**Exit criteria**

- [ ] Three test users who have not seen the app each get a correct timeline for a theme of their choice within one search, without help (NFR9).
- [ ] Every citation chip opens the right paragraph (automated check over the 30 gold themes).
- [ ] "No mention" cards always show **Why?** with at least one closest paragraph or "nothing close".
- [ ] Works at 375 px and 1440 px widths; keyboard-only run through search → card → citation → back works.
- [ ] Lighthouse accessibility score **≥ 90**.

---

## Phase 8 — Testing

**Goal:** prove with numbers that PolicyTrail meets the targets in *PS §17* and that each advanced layer earns its place. Implements *PS §17* and *§21.1*.

**Tasks**

- [ ] **Unit tests** — parsing, cleaning, segmentation, checks, amounts, BM25 tokenisation, RRF, threshold logic, word filter, guard rules, manifest and change detection (fake HTTP).
- [ ] **Integration tests** — full pipeline for 5 fixed themes with Groq **mocked** (recorded responses), asserting the mentioned / not-mentioned decision per speech.
- [ ] **Evaluation run** `policytrail eval` — all metrics of *PS §17.2*, out-of-fold over all 30 themes, with bootstrap 95% CIs and live Groq; results to `eval/report.md` and `eval/results/*.json` (also feeds the evaluation page).
- [ ] **Ablation** — variants A–F of *PS §17.3* plus **A19 quotes-only** and **F without absence audit**; table + bar chart with CIs; McNemar's test between consecutive variants.
- [ ] **Property-based tests** (`hypothesis`): segmentation never loses or duplicates text; RRF is order-independent of input lists and stable on ties; absence audit never misses a planted whole-word term.
- [ ] **Snapshot tests**: timeline JSON for 5 fixed themes with mocked Groq stored as golden files; any diff must be reviewed.
- [ ] **Dependency audit**: `pip-audit` in CI with no high-severity findings.
- [ ] **Red-team** — full run of `eval/redteam.yaml`.
- [ ] **Regression gate script** — compares a new evaluation with the last published one; fails if any metric drops by more than 2 points (used by the monthly workflow in Phase 9).
- [ ] **Performance** — 20 timelines: median and 95th-percentile latency; Groq calls per timeline; memory peak.
- [ ] **Sync dry run** against the live site from a GitHub Actions runner (checks the site does not refuse that network; *PS §25 F7*).
- [ ] Coverage report.

**Files produced:** `tests/**`, `eval/report.md`, `eval/results/`, `scripts/regression_gate.py`.

**Exit criteria**

- [ ] All unit and integration tests pass; line coverage **≥ 80%** for `ingest/`, `index/`, `online/`, `sync/`.
- [ ] Every metric in *PS §17.2* meets its target, or the report states the gap and the reason.
- [ ] Ablation shows each layer's effect; the full system (F) is best or equal on year-level accuracy and "No mention" precision/recall.
- [ ] Latency: median **< 15 s**, 95th percentile **< 25 s** (NFR4).
- [ ] The regression gate script correctly fails on a deliberately broken build (e.g. threshold set to 0).

---

## Phase 9 — Deploy on Render

**Goal:** PolicyTrail live on a public Render URL, updating itself every month: GitHub Actions checks the budget site on a fixed date, ingests anything new, runs the quality gate and publishes by committing, which redeploys Render automatically. Implements *ARCH §4–6* and *§11* on the free stack.

**Tasks**

*Container*

- [ ] Multi-stage `Dockerfile`: stage 1 builds the UI (Node); stage 2 Python slim with app, UI build, `data/indexes/<ACTIVE version>` and the fastembed model files **downloaded at build time** (so start-up needs no download).
- [ ] Start command: `uvicorn policytrail.api.main:app --host 0.0.0.0 --port $PORT`.
- [ ] `GET /api/health`: active index version, speeches in window, last sync run (read from `data/sync_runs.jsonl`).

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

| Feature (*PS §14*) | Phase |
|---|---:|
| C1 Paragraph-level ingestion | 1–2 |
| C2 Embedding index + baseline generation | 3, 5 |
| C3 Per-speech retrieval | 4 |
| C4 "No mention" | 4 |
| C5 Citations | 5 |
| C6 Neutral template + refusal | 5, 6 |
| C7 Simple timeline UI | 7 |
| A1 Hybrid retrieval | 3–4 |
| A2 Contextual chunks | 2 |
| A3 Query expansion | 4 |
| A4 Re-ranking | 4 |
| A5 Calibrated gate + confidence | 4 |
| A6 Explainable "No mention" | 4, 7 |
| A7 Quote-first + claim verification | 5, 6 |
| A8 Three-layer neutrality guardrail | 6 |
| A9 Scheme knowledge graph | 5, 7 |
| A10 Amount extraction | 2, 7 |
| A11 Wording-change tracker | 5, 7 |
| A12 Query planner | 5 |
| A13 Filters | 7 |
| A14 Visuals | 7 |
| A15 Evaluation + ablation | 4, 8 |
| A16 Absence audit | 4 |
| A17 PDF deep links + quote highlight | 7 |
| A18 Answer provenance (receipt) | 5, 7 |
| A19 Quotes-only mode | 5, 7 |
| A20 Independent verifier | 6 |
| A21 Theme atlas | 5, 7 |
| A22 Public evaluation page | 7, 8 |
| Statistical evaluation (*PS §17.5*) | 4, 8 |
| Monthly scheduled update (*ARCH §4*) | 1, 9 |
| Index versioning and rollback (*ARCH §6*) | 3, 9 |
| Stretch S1–S8 | After Phase 9, if time allows |

---

## Open items to confirm

| Item | Why it matters | When |
|---|---|---|
| Exact live Groq model names and this account's rate limits | Groq retires models; limits are per model and per organisation and decide how many timelines per minute are possible | Phase 0 |
| Render free instance memory | Third-party sources say 512 MB; not confirmed from Render's own docs. Phase 3 measures the app's memory against it | Phase 3 / 9 |
| Whether indiabudget.gov.in serves GitHub Actions runners | The site sometimes refuses automated clients (HTTP 403) | Phase 8 |
| Qdrant embedded mode on the free instance | Expected to be fine for ~900 vectors; switch to Qdrant Cloud only if needed (note: its free clusters are suspended after a week without use) | Phase 3 |
| Repository visibility (public / private) | GitHub Actions minutes and the 60-day inactivity rule differ | Phase 0 |
