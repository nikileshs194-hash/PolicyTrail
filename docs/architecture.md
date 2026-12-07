# PolicyTrail — System Architecture

**Version 1.1 · 8 December 2026**
Derived from [problem statement.md](problem%20statement.md). Section numbers in brackets (e.g. *§9 G2*, *FR4*) refer to that document.

> Sections 1–16 describe the design in general terms (SQLite, FAISS, APScheduler). The project is built on the **free stack** in [implementation.md](implementation.md). [Section 17](#17-deployment-profiles--general-design-vs-free-stack) maps every general component to its free-stack equivalent; where they differ, Section 17 wins. Version 1.1 adds the absence audit, PDF deep links, provenance, quotes-only mode and the theme atlas (*§14.2 A16–A22*).

---

## Contents

1. [Architecture at a glance](#1-architecture-at-a-glance)
2. [Design principles](#2-design-principles)
3. [Component overview](#3-component-overview)
4. [Offline plane — monthly scheduled acquisition](#4-offline-plane--monthly-scheduled-acquisition)
5. [Offline plane — ingestion and indexing pipeline](#5-offline-plane--ingestion-and-indexing-pipeline)
6. [Index versioning and zero-downtime publish](#6-index-versioning-and-zero-downtime-publish)
7. [Online plane — query-time retrieval](#7-online-plane--query-time-retrieval)
8. [Guardrail architecture](#8-guardrail-architecture)
9. [Data stores and data model](#9-data-stores-and-data-model)
10. [Configuration](#10-configuration)
11. [Deployment](#11-deployment)
12. [Observability and audit](#12-observability-and-audit)
13. [Failure handling](#13-failure-handling)
14. [Code layout](#14-code-layout)
15. [Requirement traceability](#15-requirement-traceability)
16. [Decisions and alternatives](#16-decisions-and-alternatives)
17. [Deployment profiles — general design vs free stack](#17-deployment-profiles--general-design-vs-free-stack)
18. [Provenance, prompt and model versioning](#18-provenance-prompt-and-model-versioning)

---

## 1. Architecture at a glance

PolicyTrail is split into two planes that share a versioned data store:

| Plane | When it runs | What it does |
|---|---|---|
| **Offline plane** | Automatically on a **fixed date every month** (and on demand) | Visits the official budget website, detects new or updated speech PDFs, downloads them, and runs them through ingestion and indexing. Publishes a new index version only if it passes quality checks. |
| **Online plane** | On every user request | **Online retrieval**: expands the theme, searches every speech live against the current index, re-ranks, decides "mentioned / no mention" per speech, generates a cited neutral timeline, verifies it, and returns it. |

```mermaid
flowchart LR
    subgraph OFF["Offline plane<br/>(scheduled, monthly)"]
        SCH["Scheduler<br/>fixed date each month"]
        ACQ["Acquisition<br/>discover, check, download"]
        ING["Ingestion and indexing<br/>parse, enrich, embed, index"]
        QG["Quality gate<br/>validation and regression eval"]
        SCH --> ACQ --> ING --> QG
    end

    subgraph STORE["Versioned data store"]
        RAW[("Raw PDF store<br/>+ speech manifest")]
        IDX[("Index versions<br/>paragraphs, BM25, vectors, graph")]
        PTR[("Active index pointer")]
    end

    subgraph ON["Online plane<br/>(every request)"]
        UI["Web UI"]
        API["Query API"]
        RET["Online retrieval<br/>and answer pipeline"]
        UI --> API --> RET
    end

    SRC["indiabudget.gov.in<br/>official speech PDFs"] --> ACQ
    ACQ --> RAW
    ING --> IDX
    QG -->|"publish if passed"| PTR
    PTR -->|"read current version"| RET
    IDX --> RET
```

---

## 2. Design principles

| # | Principle | Why |
|---|---|---|
| P1 | **The speech PDF is the only source of truth.** Nothing enters the index except text from an official speech PDF. | Guardrails G1 and G4 (*§9*). |
| P2 | **Identify a speech by its content, not its URL.** The title page ("BUDGET 2025-2026", "INTERIM BUDGET 2024-2025") decides which speech a file is. | The site uses inconsistent filenames and has broken links (*§25 F3*). |
| P3 | **Detect change by content hash.** A new `Last-Modified` date alone is not a new speech. | The archive copy of Budget 2025-26 has a `Last-Modified` of 24 Nov 2025 although it was presented on 1 Feb 2025 — files are re-uploaded without changes. |
| P4 | **Never break the live system.** The offline plane builds a new index version beside the live one and switches only after checks pass. | Online retrieval must keep working during and after a failed run. |
| P5 | **Every answer is reproducible.** Each answer records the index version it was built from. | NFR5, NFR11 (*§16*). |
| P6 | **Retrieval is per speech.** The online plane always searches every speech in the window separately. | Guardrail G2 (*§9*), per-speech retrieval (*§12*). |
| P7 | **Polite, transparent crawling.** One visit a month, low request rate, no attempt to get around access controls. | The site sometimes answers automated clients with HTTP 403 (*§25 F7*). |

---

## 3. Component overview

```mermaid
flowchart TB
    subgraph EXT["External"]
        SITE["indiabudget.gov.in"]
        LLM["LLM provider<br/>hosted API or local model"]
    end

    subgraph WORKER["Worker container (offline plane)"]
        S["Scheduler<br/>APScheduler, cron trigger"]
        D["Discoverer<br/>finds speech links"]
        C["Change detector<br/>HEAD + SHA-256"]
        DL["Downloader<br/>staging + validation"]
        P["Ingestion pipeline<br/>parse to paragraphs"]
        E["Enrichment<br/>schemes, amounts, graph"]
        B["Index builder<br/>BM25 + embeddings"]
        G["Quality gate<br/>checks + gold-set eval"]
    end

    subgraph DATA["Shared volume"]
        M[("Speech manifest<br/>SQLite")]
        R[("Raw PDF store")]
        V[("Index versions")]
        A[("Active pointer")]
        L[("Run log + audit log")]
        K[("Answer cache")]
    end

    subgraph APP["API container (online plane)"]
        API2["FastAPI<br/>/timeline, /paragraph, /health"]
        QP["Query guard + planner"]
        RT["Retriever<br/>per-speech hybrid search"]
        RR["Re-ranker + relevance gate"]
        GN["Generator<br/>quote-first, cited"]
        VF["Verifier<br/>claims, citations, neutrality"]
    end

    UI2["UI container<br/>Streamlit or React"]

    S --> D --> C --> DL --> P --> E --> B --> G
    SITE --> D
    SITE --> C
    SITE --> DL
    DL --> R
    C --> M
    DL --> M
    B --> V
    G -->|"switch on pass"| A
    S --> L
    G --> L

    UI2 --> API2 --> QP --> RT --> RR --> GN --> VF --> API2
    A --> RT
    V --> RT
    QP --> LLM
    GN --> LLM
    VF --> LLM
    E --> LLM
    API2 --> K
    API2 --> L
```

| Component | Plane | Responsibility | Problem-statement link |
|---|---|---|---|
| Scheduler | Offline | Fires the monthly run on a fixed date; supports manual runs; prevents overlapping runs | New requirement |
| Discoverer | Offline | Reads the speech pages and the per-year folders; lists candidate speech PDFs | *§25 F1–F3* |
| Change detector | Offline | Decides new / updated / unchanged per candidate | *§20* (file changes after release) |
| Downloader | Offline | Downloads to staging, validates, identifies the speech, stores by hash | *§7.2*, *§0.5* |
| Ingestion pipeline | Offline | PDF → numbered paragraphs with Part, section, pages | FR1, C1 |
| Enrichment | Offline | Contextual chunks, scheme extraction, amounts, knowledge graph | A2, A9, A10 |
| Index builder | Offline | BM25 + vector index per index version | FR2, A1 |
| Quality gate | Offline | Structural checks + regression evaluation before publishing | *§17*, *§21.1* |
| Query API | Online | HTTP endpoints, caching, logging | S6, FR9 |
| Query guard + planner | Online | Intent check, refusal, expansion, intersection planning | FR3, A3, A8, A12 |
| Retriever | Online | Per-speech BM25 + vector search, Reciprocal Rank Fusion | FR4, A1 |
| Re-ranker + relevance gate | Online | Cross-encoder scores, threshold, confidence, "No mention" | FR4.3–FR5, A4–A6 |
| Generator | Online | Quote-first neutral statements with `[Speech, Para N]` | FR6, A7 |
| Verifier | Online | Claim check, citation check, judgement-word filter, neutrality check | FR7, A7, A8 |
| UI | Online | Timeline, heatmap, citation viewer, compare, export | FR9, A14 |

---

## 4. Offline plane — monthly scheduled acquisition

### 4.1 Schedule

| Setting | Default | Notes |
|---|---|---|
| Trigger | **5th of every month, 02:00 IST** (`cron: 0 2 5 * *`, timezone `Asia/Kolkata`) | A fixed date, configurable. The 5th is chosen so that a budget presented on 1 February (or in July in an election year) is picked up within 4 days, after the site has settled. |
| Missed run | If the worker was down at the scheduled time, run once on start-up when the last successful run is older than 35 days | APScheduler `misfire_grace_time` + `coalesce=True`, plus a start-up check |
| Overlap | Only one run at a time (file lock on the data volume) | A manual run while a scheduled run is active is refused |
| Manual run | `policytrail sync --now` (CLI) or `POST /admin/sync` | For demos and for the day a budget is presented |
| Dry run | `policytrail sync --dry-run` | Discover and check only; download nothing |

### 4.2 Monthly run — end to end

```mermaid
flowchart TD
    T["Scheduler fires<br/>5th of month, 02:00 IST"] --> LOCK{"Run lock<br/>free?"}
    LOCK -->|"no"| SKIP["Skip run<br/>log 'already running'"]
    LOCK -->|"yes"| DISC["Discover candidates<br/>home page + speech archive + per-year folders"]
    DISC --> LOOP["For each candidate URL"]
    LOOP --> HEAD["HEAD request<br/>status, size, Last-Modified, ETag"]
    HEAD --> H404{"Status 200<br/>and PDF?"}
    H404 -->|"no (404, 403, not PDF)"| FB["Try fallback URL<br/>per-year folder pattern"]
    FB --> HEAD2{"Fallback<br/>works?"}
    HEAD2 -->|"no"| WARN["Record warning<br/>keep last good copy"]
    HEAD2 -->|"yes"| META
    H404 -->|"yes"| META{"Size, Last-Modified or ETag<br/>differ from manifest?"}
    META -->|"no"| UNCH["Unchanged<br/>no download"]
    META -->|"yes, or URL is new"| DLD["Download to staging"]
    DLD --> HASH{"SHA-256 already<br/>in manifest?"}
    HASH -->|"yes"| SAME["Same file re-uploaded<br/>update metadata only"]
    HASH -->|"no"| VAL["Validate PDF<br/>opens, has text, title page found"]
    VAL --> VOK{"Valid?"}
    VOK -->|"no"| REJ["Reject file<br/>log reason, alert"]
    VOK -->|"yes"| IDN["Identify speech from title page<br/>year, Interim or full"]
    IDN --> NEWQ{"Speech already<br/>known?"}
    NEWQ -->|"no"| NEWS["NEW speech<br/>add to manifest"]
    NEWQ -->|"yes"| UPD["UPDATED speech<br/>new version of same speech"]
    NEWS --> STORE["Store as raw/speech_id/sha256.pdf<br/>mark for ingestion"]
    UPD --> STORE
    STORE --> NEXT["Next candidate"]
    UNCH --> NEXT
    SAME --> NEXT
    WARN --> NEXT
    REJ --> NEXT
    NEXT --> ANY{"Anything marked<br/>for ingestion?"}
    ANY -->|"no"| DONE["Finish run<br/>status 'no change'"]
    ANY -->|"yes"| PIPE["Start ingestion pipeline<br/>(Section 5)"]
```

### 4.3 Discovery

The discoverer never trusts a single page, because the official site has broken archive links and moves the current speech to a different place each year (*§25 F2, F3*).

| Source | What it gives | Example |
|---|---|---|
| Home page `index.php` | The **current** year's speech, published on budget day | `doc/Budget_Speech.pdf` (2026-27) |
| Archive page `bspeech.php` | All previous speeches, 1947-48 onwards | `doc/bspeech/bs2025_26.pdf` |
| Per-year folder pattern | Working copies when archive links are broken | `budget2023-24/doc/budget_speech.pdf` |
| Manifest | URLs that worked last time | kept per speech |

Candidate filter: only links whose text or path matches a speech pattern (`Speech`, `bspeech`, `budget_speech`) and end in `.pdf`. Word files are ignored (the 2026-27 Word link is a 20-byte file — *§25 F2*). Other budget documents (Budget Highlights, Implementation of Budget Announcements, Finance Bill) are **never** downloaded (*§8*, *§25 F5–F6*).

### 4.4 Change detection — the three cases

| Case | How it is detected | Action |
|---|---|---|
| **New speech** | Title page names a speech not in the manifest (e.g. "BUDGET 2027-2028") | Add to manifest, ingest, extend the timeline |
| **Updated speech** | Title page names a known speech, but the SHA-256 is new | Store as a new version, re-ingest **that speech only**, keep the old version for audit |
| **Unchanged** | Same size / `Last-Modified` / `ETag` as the manifest, or same SHA-256 after download | Nothing to ingest; refresh "last checked" time |

Why hash and not dates: the server's `Last-Modified` changes when files are re-uploaded (Budget 2025-26: presented 1 Feb 2025, archive file dated 24 Nov 2025). The same speech also exists at two URLs (archive and per-year folder), and the hash lets the system recognise both as one file.

### 4.5 Speech identification and the five-year window

The title page of every speech carries the same pattern (verified on all six files — *§0.5*):

```text
GOVERNMENT OF INDIA
[INTERIM] BUDGET 2025-2026
SPEECH OF NIRMALA SITHARAMAN, MINISTER OF FINANCE
```

From this the downloader sets `speech_id` (`2025-26`, `2024-25-interim`), `kind` (full / interim) and the fiscal year. The presentation date comes from the manifest seed or is entered by an admin when a new speech appears.

**Rolling window.** The timeline covers the **latest five financial years** (*§7.2*). When Budget 2027-28 arrives, 2027-28 joins the active window and 2022-23 leaves it. Speeches that leave the window stay in the raw store and the index (so citations in old answers still resolve) but are excluded from new timelines. The window size is a configuration value.

### 4.6 Validation before anything is accepted

| Check | Rule | On failure |
|---|---|---|
| Content type | Response is `application/pdf` and file starts with `%PDF` | Reject |
| Size | Between 100 KB and 20 MB | Reject |
| Opens | PyMuPDF opens it; at least 20 pages | Reject |
| Text layer | At least 20,000 characters of text (not a scanned image) | Reject, alert (would need OCR) |
| Title page | Matches the title pattern above | Reject, alert |
| Window | Fiscal year is within or newer than the active window | Store but do not ingest older years |

### 4.7 Crawling etiquette

- One scheduled visit a month; about 10–15 requests per run (two pages, a handful of HEAD requests, downloads only when something changed).
- At least 2 seconds between requests; 3 retries with exponential back-off for timeouts and HTTP 5xx.
- A plain, honest user-agent naming the project (no personal details).
- **HTTP 403 is respected:** the run records the refusal, keeps the last good copies and raises an alert for an admin to download the file manually into `data/inbox/`, which the next run picks up. The system never tries to get around access controls.

---

## 5. Offline plane — ingestion and indexing pipeline

Runs automatically after acquisition marks at least one speech, or manually with `policytrail ingest`.

```mermaid
flowchart TD
    IN["Speeches marked for ingestion<br/>new or updated"] --> PARSE["1 Parse PDF<br/>lines with page, font size, bold"]
    PARSE --> CLEAN["2 Clean<br/>drop headers, footers, page numbers<br/>re-join hyphenated words"]
    CLEAN --> SEG["3 Segment<br/>numbered paragraphs, Part A or B,<br/>section headings, skip annexures"]
    SEG --> CHK{"4 Structural checks<br/>numbering continuous?<br/>count near last printed number?"}
    CHK -->|"fail"| STOP["Stop this speech<br/>alert, keep previous version"]
    CHK -->|"pass"| CTX["5 Contextual chunks<br/>year, Part, section and para number<br/>prefixed to each paragraph"]
    CTX --> ENR["6 Enrichment (LLM, cached)<br/>schemes, amounts, aliases"]
    ENR --> KG["7 Knowledge graph<br/>scheme to speech and paragraph links"]
    CTX --> EMB["8 Embeddings<br/>only for new or changed paragraphs"]
    CTX --> BM["9 BM25 index<br/>rebuilt for the version"]
    EMB --> VER["10 Assemble new index version<br/>v-YYYYMMDD-n"]
    BM --> VER
    KG --> VER
    VER --> GATE{"11 Quality gate<br/>regression eval on gold set"}
    GATE -->|"metrics dropped"| HOLD["Do not publish<br/>alert, live version unchanged"]
    GATE -->|"pass"| PUB["12 Publish<br/>switch active pointer"]
    PUB --> CACHE["13 Clear answer cache<br/>notify admin"]
```

### 5.1 Pipeline stages

| # | Stage | Output | Notes |
|---|---|---|---|
| 1–3 | Parse, clean, segment | `paragraphs` rows (*§7.4* schema) | FR1.1–FR1.6 |
| 4 | Structural checks | Pass / fail per speech | Paragraph numbers continuous; highest number within ±2 of the last printed number; no empty paragraphs; Part A found |
| 5 | Contextual chunks | Text to embed and to BM25-index | A2; follows Contextual Retrieval (*§25 F10*) |
| 6 | Enrichment | Scheme mentions, amounts (as written), alias table | A9, A10; LLM calls cached by paragraph hash, so re-runs cost nothing for unchanged text |
| 7 | Knowledge graph | Nodes: Scheme, Sector, Speech, Paragraph; edges `mentioned_in`, `belongs_to` | A9 |
| 8 | Embeddings | Vector per paragraph | **Incremental**: only paragraphs whose text hash is new are embedded |
| 9 | BM25 | Keyword index | Small (~900 paragraphs), rebuilt in seconds |
| 10 | Assemble version | Directory `indexes/v-20270205-1/` | Immutable once written |
| 11 | Quality gate | Pass / hold | See 5.2 |
| 12 | Publish | Active pointer updated | Section 6 |
| 13 | Cache clear | Empty answer cache | Old answers would cite an outdated version |

### 5.2 Quality gate

A new index version is published only if all checks pass:

| Check | Rule |
|---|---|
| Coverage | Every speech in the active window has paragraphs in the new version |
| Unchanged speeches | Paragraph text and numbers identical to the previous version |
| Regression evaluation | Year-level mention accuracy and "No mention" precision/recall on the gold set (*§17.1*) do not drop by more than 2 points compared with the live version |
| Citation spot check | 20 random paragraphs: stored text matches a fresh extraction from the PDF |

When a **new** speech arrives, the gold set has no labels for it yet. The gate then checks the existing speeches only, publishes, and opens a task to label the new speech for the next evaluation.

---

## 6. Index versioning and zero-downtime publish

```mermaid
flowchart LR
    subgraph VERSIONS["indexes/ (immutable versions)"]
        V1["v-20270105-1<br/>6 speeches"]
        V2["v-20270205-1<br/>7 speeches, new budget"]
    end
    PTR["ACTIVE pointer file<br/>points to one version"]
    Q1["Request A<br/>started before switch"] -->|"pinned to"| V1
    Q2["Request B<br/>started after switch"] -->|"pinned to"| V2
    PTR -->|"before publish"| V1
    PTR -.->|"after publish"| V2
```

- Each version is a self-contained, read-only directory: paragraphs, BM25 index, vector index, knowledge graph, and a `version.json` with speech hashes, model names and evaluation scores.
- Publishing writes the new version name to a temporary file and renames it over `ACTIVE` (an atomic rename), so readers never see a half-written pointer.
- The API reloads the active version when the pointer changes (checked every 60 s, or on `POST /admin/reload`). A request is **pinned** to the version it started with, so it never mixes paragraphs from two versions.
- Every response includes `index_version`; the citation viewer opens the paragraph from that exact version.
- The last three versions are kept; **rollback** = point `ACTIVE` back to an older version.

---

## 7. Online plane — query-time retrieval

Retrieval happens **live, per request**, against the active index version. Nothing about a theme is precomputed; any theme the user types is searched across every speech at that moment.

### 7.1 Request flow

```mermaid
flowchart TD
    U["User enters a theme<br/>e.g. 'Skilling'"] --> API["Query API<br/>POST /timeline"]
    API --> PIN["Pin active index version"]
    PIN --> CACHE{"Answer cache hit?<br/>key: theme + version"}
    CACHE -->|"yes"| OUT
    CACHE -->|"no"| GUARD{"Query guard<br/>judgement, advice,<br/>out-of-dataset, injection?"}
    GUARD -->|"judgement"| REFUSE["Polite refusal<br/>+ neutral timeline offer"]
    GUARD -->|"advice or invalid"| DECL["Decline<br/>out of scope"]
    GUARD -->|"ok"| PLAN["Query planner<br/>single theme, intersection,<br/>comparison, filters"]
    PLAN --> EXP["Query expansion<br/>LLM terms + theme dictionary"]
    EXP --> FAN["Fan out: one retrieval task<br/>per speech in the window"]
    FAN --> S1["Speech 1<br/>BM25 + vector, RRF"]
    FAN --> S2["Speech 2<br/>BM25 + vector, RRF"]
    FAN --> SN["Speech N<br/>BM25 + vector, RRF"]
    S1 --> RR["Cross-encoder re-rank<br/>per speech"]
    S2 --> RR
    SN --> RR
    RR --> GATE{"Relevance gate<br/>per speech"}
    GATE -->|"no paragraph passes"| AUDT{"Absence audit<br/>literal term in any paragraph<br/>of this speech?"}
    AUDT -->|"hit re-scored and passes"| GEN
    AUDT -->|"no hit, or hit below threshold"| NM["'No mention' card<br/>+ closest paragraphs, confidence"]
    GATE -->|"paragraphs pass"| BORD{"Borderline<br/>scores?"}
    BORD -->|"yes"| LLMCHK["LLM yes or no<br/>relevance check"]
    BORD -->|"no"| GEN
    LLMCHK --> GEN["Generation per speech<br/>quote first, neutral,<br/>[Speech, Para N]"]
    GEN --> VERI["Verification<br/>claim check, citation check,<br/>judgement-word filter, neutrality"]
    VERI --> LINK["Cross-year linking<br/>knowledge graph tags"]
    NM --> ASM["Assemble timeline<br/>every speech present, date order"]
    LINK --> ASM
    ASM --> STORE2["Cache + audit log"]
    STORE2 --> OUT["Response<br/>timeline JSON + index_version"]
```

### 7.2 Stage details

| Stage | Method | Default settings | Requirement |
|---|---|---|---|
| Query guard | Rules (word lists, patterns) first, LLM classifier for unclear cases | Max theme length 200 characters | FR3.2, A8 layer 1, E5–E7, E13, E18 |
| Planner | LLM structured output: `{themes[], mode, filters}` | Modes: single, intersection, compare | A12, E14 |
| Expansion | LLM terms + curated dictionary; terms shown to the user | Up to 12 terms | FR3.3–FR3.4, A3 |
| Per-speech retrieval | BM25 top 30 + vector top 30 **inside each speech**, merged with Reciprocal Rank Fusion (k = 60) | Runs for all speeches in parallel | FR4.1–FR4.2, A1, *§25 F11* |
| Re-ranking | Cross-encoder on the fused top 20 per speech | | FR4.3, A4 |
| Relevance gate | Calibrated threshold on re-ranker score; LLM check in the borderline band | Threshold and band tuned on the gold set | FR4.4–FR5.2, A5 |
| Absence audit | Before "No mention": whole-word, alias-aware sweep of **every** paragraph of the speech for the expanded terms; hits force-scored by the re-ranker | Fuzzy only for terms ≥ 6 characters, max 1 edit | G2, A16 |
| "No mention" | No paragraph passes (including audit hits) → card with top 3 closest paragraphs, audit hits marked "term present, not about the theme", scores and confidence | | G2, A6 |
| Quotes-only mode | Skip generation and LLM verification; return gated paragraphs with their best-matching sentence as the quote | On request (`mode=extractive`) or automatically when the LLM is unavailable | A19 |
| Generation | One short prompt **per speech** (not one long prompt with all years) | Max 8 paragraphs per speech; temperature 0 | FR6, A7, *§25 F15* |
| Verification | NLI / LLM judge per sentence; citation must be in the retrieved set; word filter; neutrality check | Failing sentences removed, then re-checked | FR7, A7, A8 |
| Cross-year linking | Look up schemes of the cited paragraphs in the graph | | FR8, A9 |

### 7.3 Why this design makes the guardrails hold

- **Every year appears (G2):** the fan-out creates one result slot per speech before any ranking, so a busy year cannot crowd out a quiet one.
- **Only what the speech says (G1):** the generator sees only retrieved paragraphs; the verifier rejects any sentence or citation not backed by them.
- **No judgement (G3):** three independent checks (question, word filter, neutrality model), each logged.

### 7.4 API

| Endpoint | Purpose |
|---|---|
| `POST /timeline` | Body: `{theme, filters?, compare_with?, mode?: "summary" \| "extractive"}` → timeline JSON (*§11*), including `index_version`, expanded terms, per-speech confidence and the provenance receipt (*§18*) |
| `GET /source/{speech_id}/{sha256}.pdf` | The stored official PDF, served only if the hash is in the manifest; the UI opens it at `#page=N` (A17) |
| `GET /atlas` | Precomputed theme × speech counts for the heatmap (A21) |
| `GET /evaluation` | Latest evaluation results with confidence intervals (A22) |
| `GET /paragraph/{index_version}/{speech_id}/{para_no}` | Full original paragraph, section, Part, pages |
| `GET /speeches` | Speeches in the active window, with hashes and last-checked dates |
| `GET /health` | Active version, last sync run, last sync status |
| `POST /admin/sync`, `POST /admin/reload`, `POST /admin/rollback` | Admin only (token-protected) |

### 7.5 Performance budget

Target: full timeline under 15 s, cached repeat under 2 s (NFR4).

| Step | Expected time |
|---|---|
| Guard + planner + expansion | 1–2 s (one LLM call; rules first) |
| Per-speech retrieval (parallel) | < 0.2 s (~900 paragraphs in memory) |
| Re-ranking (6 × 20 pairs) | 0.5–1.5 s on CPU |
| Generation (6 parallel prompts) | 3–6 s |
| Verification (parallel) | 2–4 s |
| **Total** | **~7–14 s** |

The UI can show each speech's card as soon as it is verified, so the first card appears within a few seconds.

---

## 8. Guardrail architecture

```mermaid
flowchart LR
    Q["User question"] --> L1{"Layer 1<br/>intent check"}
    L1 -->|"judgement or advice"| R1["Refuse politely<br/>log"]
    L1 -->|"ok"| PIPE["Retrieval and generation"]
    PIPE --> L2{"Layer 2<br/>judgement-word filter"}
    L2 -->|"word found outside a quote"| FIX["Remove or rewrite sentence<br/>log"]
    L2 -->|"clean"| L3{"Layer 3<br/>claim and neutrality check"}
    FIX --> L3
    L3 -->|"unsupported or opinion"| DROP["Drop sentence<br/>log"]
    L3 -->|"supported and neutral"| OK["Return answer"]
    DROP --> OK
    R1 --> AUD[("Guardrail audit log")]
    FIX --> AUD
    DROP --> AUD
```

Each audit entry stores: time, index version, theme, layer, rule or model that fired, the removed text, and the reason (NFR11).

---

## 9. Data stores and data model

```mermaid
flowchart TB
    subgraph ACQ2["Acquisition data"]
        MAN["speech_manifest<br/>one row per speech"]
        FIL["speech_files<br/>one row per downloaded version"]
        RUN["sync_runs<br/>one row per scheduled or manual run"]
    end
    subgraph IDXV["Index version (read-only)"]
        PAR["paragraphs<br/>id, speech_id, para_no, part,<br/>section, text, pages, text_hash"]
        VEC["vector index<br/>one vector per paragraph"]
        BMI["BM25 index"]
        GR["knowledge graph<br/>schemes, sectors, links"]
        AMT["amounts<br/>value as written, unit, para"]
    end
    subgraph RUNTIME["Runtime data"]
        CAC["answer cache<br/>theme + version"]
        AUDL["audit log"]
        FB2["feedback"]
    end
    MAN --> FIL
    FIL -->|"active file per speech"| PAR
    PAR --> VEC
    PAR --> BMI
    PAR --> GR
    PAR --> AMT
```

### 9.1 Acquisition tables (SQLite, `data/policytrail.db`)

**`speech_manifest`**

| Column | Example | Notes |
|---|---|---|
| `speech_id` | `2024-25-interim` | Primary key |
| `label` | `Interim Budget 2024-25` | Display name |
| `kind` | `interim` | `full` / `interim` |
| `fiscal_year` | `2024-25` | |
| `date_presented` | `2024-02-01` | |
| `known_urls` | JSON list | Archive URL + per-year folder URL |
| `active_sha256` | `7eac2256…` | File currently used |
| `last_checked_at` | `2027-01-05T02:00:41+05:30` | |
| `in_window` | `true` | Part of the five-year window |

**`speech_files`**

| Column | Example |
|---|---|
| `sha256` | `7eac2256…` (primary key) |
| `speech_id` | `2024-25-interim` |
| `source_url` | `https://www.indiabudget.gov.in/doc/bspeech/bs2024_25(I).pdf` |
| `bytes` | `1485022` |
| `http_last_modified`, `http_etag` | as returned by the server |
| `downloaded_at` | `2026-12-07T22:26:00+05:30` |
| `pages`, `text_chars` | `32`, `36015` |
| `status` | `active` / `superseded` / `rejected` |

**`sync_runs`**

| Column | Example |
|---|---|
| `run_id` | `2027-02-05T02:00` |
| `trigger` | `schedule` / `manual` / `startup-catchup` |
| `started_at`, `finished_at` | |
| `candidates_found`, `unchanged`, `new`, `updated`, `rejected`, `errors` | counts |
| `index_version_published` | `v-20270205-1` or empty |
| `status` | `no-change` / `published` / `held-by-gate` / `failed` |

### 9.2 File layout on the data volume

```text
data/
├── policytrail.db                 # manifest, files, runs, audit, feedback
├── raw/
│   ├── 2025-26/
│   │   └── 6448cfde….pdf          # stored by SHA-256; old versions kept
│   └── ...
├── staging/                       # downloads in progress; emptied each run
├── inbox/                         # manual drop folder (used when the site refuses)
├── indexes/
│   ├── v-20261207-1/
│   │   ├── version.json           # speech hashes, models, eval scores
│   │   ├── paragraphs.parquet
│   │   ├── bm25.pkl
│   │   ├── vectors.faiss
│   │   ├── graph.json
│   │   └── amounts.parquet
│   └── ACTIVE                     # one line: the live version name
└── cache/
```

---

## 10. Configuration

`config/policytrail.yaml` (values here are defaults; secrets come from environment variables):

```yaml
sync:
  schedule: "0 2 5 * *"          # 02:00 on the 5th of every month
  timezone: "Asia/Kolkata"
  catch_up_if_older_than_days: 35
  base_url: "https://www.indiabudget.gov.in"
  discovery_pages: ["index.php", "bspeech.php"]
  year_folder_pattern: "budget{fy}/doc/budget_speech.pdf"
  request_delay_seconds: 2
  max_retries: 3
  user_agent: "PolicyTrail/1.0 (academic mini project)"

window:
  financial_years: 5              # latest five fiscal years; interim speeches included

ingestion:
  min_pages: 20
  min_text_chars: 20000
  max_para_gap_warning: 3

retrieval:
  bm25_top_k: 30
  vector_top_k: 30
  rrf_k: 60
  rerank_top_n: 20
  max_paragraphs_per_speech: 8
  relevance_threshold: null       # set by cross-validated calibration on the gold set
  borderline_band: null

absence_audit:
  enabled: true
  match: "whole_word_case_insensitive"
  fuzzy_min_term_length: 6
  fuzzy_max_edits: 1

models:                           # free stack (implementation.md); verify names in Phase 0
  embedding: "BAAI/bge-small-en-v1.5"            # fastembed, local ONNX
  reranker: "Xenova/ms-marco-MiniLM-L-6-v2"      # fastembed cross-encoder, local
  llm_generate: "${POLICYTRAIL_LLM_GENERATE}"    # Groq, e.g. openai/gpt-oss-120b
  llm_check: "${POLICYTRAIL_LLM_CHECK}"          # Groq, smaller model of a DIFFERENT family (A20)
  temperature: 0

prompts:
  dir: "config/prompts"           # one file per prompt; version = SHA-256 of the file

atlas:
  themes_file: "config/themes.yaml"   # precomputed at index build (A21)

quality_gate:
  max_metric_drop_points: 2
  spot_check_paragraphs: 20

index:
  keep_versions: 3
```

---

## 11. Deployment

```mermaid
flowchart LR
    USER["Browser"] --> UIC["ui<br/>Streamlit or React"]
    UIC --> APIC["api<br/>FastAPI + online retrieval"]
    subgraph HOST["Docker Compose host"]
        UIC
        APIC
        WRK["worker<br/>scheduler + acquisition<br/>+ ingestion"]
        VOL[("data volume<br/>manifest, raw PDFs,<br/>index versions, logs")]
    end
    APIC -->|"read-only"| VOL
    WRK -->|"read-write"| VOL
    WRK --> GOV["indiabudget.gov.in"]
    APIC --> LLMX["LLM provider"]
    WRK --> LLMX
```

| Container | Runs | Access to data volume |
|---|---|---|
| `ui` | Web interface | None (talks to `api`) |
| `api` | FastAPI, online retrieval pipeline, models loaded in memory | **Read-only** |
| `worker` | APScheduler (long-running), acquisition, ingestion, quality gate | Read-write |

The `api` container cannot write the index, so a bug in the online plane cannot corrupt data. One command starts everything: `docker compose up -d`. The scheduler lives inside `worker`, so the monthly run happens as long as the stack is up; for a laptop demo that is not always on, the start-up catch-up rule (*4.1*) covers missed months.

---

## 12. Observability and audit

| Signal | Where | Used for |
|---|---|---|
| Sync run summary | `sync_runs` table + `/health` | "Did this month's run happen, and what changed?" |
| Per-request trace | Structured JSON log | Theme, version, time per stage, paragraphs per speech, cache hit |
| Guardrail audit | `audit` table | Every refusal, filtered word, removed sentence (NFR11) |
| Evaluation history | `version.json` of every index version | Metrics over time; justification for each publish |
| Admin page | UI route `/admin` | Last runs, active version, most searched themes, most frequent "No mention" themes, feedback |
| Alerts | Log + optional e-mail/webhook | Run failed, file rejected, site refused (403), gate held a version |

---

## 13. Failure handling

| Failure | Detected by | System behaviour | Live system affected? |
|---|---|---|---|
| Site down / timeout | Downloader retries | 3 retries with back-off, then run ends as `failed` | No |
| HTTP 403 (refused) | HEAD / GET status | Record, alert, keep last good copy; admin can drop the file in `data/inbox/` | No |
| Archive link 404 | HEAD status | Try per-year folder URL and manifest URLs | No |
| Non-PDF or tiny file (e.g. 20-byte Word file) | Validation | Reject and log | No |
| Scanned PDF with no text | Validation (`text_chars`) | Reject, alert (OCR is out of scope for v1) | No |
| Same file re-uploaded | SHA-256 match | Update metadata only | No |
| New layout breaks paragraph parsing | Structural checks | Stop that speech, keep previous version, alert | No |
| Metrics drop after rebuild | Quality gate | Hold the version; live version unchanged | No |
| LLM provider down | API call errors | Retrieval still works; answer returns paragraphs with quotes but without summaries, marked "summary unavailable" | Partly (degraded) |
| Worker down on the scheduled date | Start-up catch-up check | Run on next start-up | No |
| Bad version published | Admin / monitoring | `POST /admin/rollback` to the previous version | Restored in < 1 min |

---

## 14. Code layout

```text
mini_project/
├── config/
│   ├── policytrail.yaml
│   ├── themes.yaml               # curated theme dictionary (expansion + atlas)
│   ├── scheme_aliases.yaml
│   ├── judgement_words.yaml
│   └── prompts/                  # versioned prompt files (§18)
├── docs/
│   ├── problem statement.md
│   ├── architecture.md
│   ├── implementation.md
│   └── edgecases.md
├── src/policytrail/
│   ├── sync/                 # offline plane: acquisition
│   │   ├── scheduler.py      # APScheduler cron job, run lock, catch-up
│   │   ├── discover.py       # home page, archive page, per-year folders
│   │   ├── detect.py         # HEAD comparison, SHA-256, new/updated/unchanged
│   │   ├── download.py       # staging, validation, speech identification
│   │   └── manifest.py       # SQLite access for manifest, files, runs
│   ├── ingest/               # offline plane: ingestion
│   │   ├── parse.py          # PDF to lines
│   │   ├── clean.py          # headers, footers, hyphenation, rupee sign
│   │   ├── segment.py        # numbered paragraphs, Part, sections
│   │   ├── checks.py         # structural checks
│   │   ├── amounts.py        # amounts and counts as written
│   │   ├── schemes.py        # scheme extraction (LLM, cached)
│   │   └── graph.py          # knowledge graph
│   ├── index/
│   │   ├── embed.py          # fastembed, cached by text hash
│   │   ├── vectordb.py       # Qdrant embedded
│   │   ├── bm25.py           # one BM25 per speech
│   │   ├── atlas.py          # precomputed theme x speech counts (A21)
│   │   ├── build.py          # version assembly
│   │   ├── gate.py           # quality gate
│   │   └── versions.py       # ACTIVE pointer, publish, rollback
│   ├── llm/
│   │   ├── groq_client.py    # one wrapper: retries, 429, cache, counting
│   │   └── prompts.py        # loads prompt files, exposes version hashes
│   ├── online/               # online plane
│   │   ├── guard.py          # intent check, refusals
│   │   ├── planner.py        # themes, modes, filters
│   │   ├── expand.py         # query expansion
│   │   ├── retrieve.py       # per-speech hybrid search + RRF
│   │   ├── rerank.py         # cross-encoder + relevance gate
│   │   ├── audit.py          # absence audit (A16)
│   │   ├── generate.py       # quote-first cited statements
│   │   ├── extractive.py     # quotes-only mode (A19)
│   │   ├── verify.py         # claims, citations, neutrality
│   │   ├── provenance.py     # answer receipt (A18)
│   │   └── timeline.py       # assembly of the final answer
│   ├── api/main.py           # FastAPI app
│   └── cli.py                # policytrail sync | ingest | publish | rollback | eval
├── ui/                       # Streamlit or React
├── eval/                     # gold set, red-team set, ablation scripts
├── tests/
├── docker-compose.yml
└── data/                     # see Section 9.2 (not committed except manifest seed)
```

---

## 15. Requirement traceability

| Requirement (problem statement) | Architecture element |
|---|---|
| G1 — only what the speech says, with year and paragraph | Generator sees retrieved paragraphs only; verifier citation and claim checks (*7.2*, *8*) |
| G2 — clear "No mention" | Per-speech fan-out + relevance gate + "No mention" card (*7.1*, *7.3*) |
| G3 — no judgement | Three-layer guardrail (*8*); implementation report never downloaded (*4.3*) |
| G4 — no outside facts | Only official speech PDFs enter the index (*P1*, *4.3*) |
| G5 — transparency | `/paragraph` endpoint pinned to `index_version` (*7.4*) |
| FR1 — ingestion | Pipeline stages 1–4 (*5.1*) |
| FR2 — indexing | Stages 8–10 (*5.1*) |
| FR3–FR8 | Online stages (*7.2*) |
| FR9 — UI | `ui` container, `/timeline` API (*7.4*, *11*) |
| NFR4 — speed | Performance budget (*7.5*) |
| NFR5 — reproducibility | Immutable versions, pinned requests, temperature 0 (*6*) |
| NFR7 — configurability | `policytrail.yaml` (*10*) |
| NFR11 — auditability | Audit log, `sync_runs` (*8*, *12*) |
| §20 risks — broken links, file changes | Discovery fallbacks, hash-based change detection (*4.3*, *4.4*) |
| New: monthly automatic update | Scheduler, acquisition, quality gate, versioned publish (*4*, *5*, *6*) |

---

## 16. Decisions and alternatives

| Decision | Chosen | Alternative considered | Reason |
|---|---|---|---|
| Scheduler | APScheduler inside the worker container | OS cron, Celery beat, GitHub Actions | One Python process, works on Windows and in Docker, supports misfire handling; Celery is heavier than a monthly job needs |
| Run date | 5th of each month, 02:00 IST | 1st of the month | Budgets are presented on 1 February (and in July in election years); the 5th picks them up within days without racing the upload |
| Change detection | HEAD comparison, then SHA-256 | Dates only | Files are re-uploaded with new dates but the same content (*P3*) |
| Speech identity | Title-page text | Filename / URL | Filenames are inconsistent; archive links break (*§25 F3*) |
| Index update | New immutable version + atomic pointer switch | Update the live index in place | Online retrieval never sees a half-built index; instant rollback |
| Retrieval | Live, per speech, at query time | Precomputed timelines for fixed themes | Users can type any theme; guardrail G2 needs per-speech evidence |
| Storage | SQLite + files on a volume | PostgreSQL, hosted vector DB | ~900 paragraphs; no server to run; easy to submit and demo |
| Embeddings | Incremental (only changed paragraphs) | Re-embed everything each run | Monthly runs usually change nothing; when one speech changes, only its paragraphs are embedded |
| Absence safety net | Deterministic absence audit over all paragraphs (A16) | Re-rank every paragraph of every speech | Re-ranking ~960 pairs per query is too slow on a free CPU instance; a string sweep costs milliseconds and catches literal mentions |
| Verifier model | Different model family from the generator (A20) | Same model checks itself | Reduces self-approval bias; deterministic checks still run either way |
| Heatmap | Precomputed atlas at build time (A21) | Live retrieval + LLM per cell | A 20-theme × 6-speech heatmap live would cost far more LLM quota than the free tier allows |

---

## 17. Deployment profiles — general design vs free stack

The general design (Sections 1–16) stays valid; the project ships on the free stack from [implementation.md](implementation.md). Where they differ, this table decides.

| Concern | General design | Free stack (what is built) |
|---|---|---|
| Scheduler | APScheduler in a worker container (*4.1*) | GitHub Actions cron `30 20 4 * *` (02:00 IST on the 5th) + `workflow_dispatch` |
| Run lock | File lock on the data volume | GitHub Actions `concurrency` group |
| Manifest, files, runs | SQLite `policytrail.db` (*9.1*) | `data/manifest.json` + `data/sync_runs.jsonl` committed to Git (diffable) |
| Raw PDFs, index versions | Shared data volume | Committed to the repository; baked into the Docker image |
| Vector store | FAISS (`vectors.faiss`) | Qdrant embedded mode (`qdrant/` folder) with `speech_id` payload filter |
| Paragraph store | `paragraphs.parquet` | Same |
| Embedding / re-ranker | bge-base / bge-reranker-base | fastembed `bge-small-en-v1.5` / MiniLM cross-encoder (fits < 400 MB with everything loaded) |
| LLM | Any hosted API or Ollama | Groq: one generation model + one smaller check model of another family |
| Publish | Atomic rename of `ACTIVE` (*6*) | Same rename, inside a commit to `main`; Render auto-deploys; old instance serves until the new one is healthy |
| Rollback | Point `ACTIVE` back | Revert the publishing commit |
| Containers | `ui`, `api`, `worker` (*11*) | One Render free web service: FastAPI serves API + built React UI; no worker |
| Audit log | `audit` table | JSON lines to stdout (Render filesystem is not persistent); locally `data/audit.jsonl` |
| Answer cache | Persistent cache folder | In-memory LRU per process (lost on sleep; acceptable) + LLM response cache committed for eval/ingest calls |
| Admin endpoints | Token-protected sync/reload/rollback | Not exposed on Render; admin actions are workflow runs and commits |
| Alerts | Log + e-mail/webhook | Failed workflow + auto-opened GitHub issue |

---

## 18. Provenance, prompt and model versioning

Every answer must be explainable after the fact (NFR5, NFR11, A18).

| Item | How it is versioned | Where it appears |
|---|---|---|
| Speech PDFs | SHA-256 | Manifest, `version.json`, receipt |
| Index | `v-YYYYMMDD-n`, immutable | Every response, citation URLs |
| Models | Exact model names from config | `version.json`, receipt |
| Prompts | One file per prompt in `config/prompts/`; version = first 12 hex chars of its SHA-256 | Receipt; part of the LLM cache key, so editing a prompt invalidates its cache |
| Thresholds | Values + the evaluation run that chose them | `version.json`, receipt |
| Code | Git commit SHA (build arg) | `/api/health`, receipt |

**Receipt example** (attached to every `/timeline` response and every export):

```json
{
  "index_version": "v-20261210-1",
  "speech_sha256": {"2025-26": "6448cfde…", "2026-27": "f874eeb4…"},
  "models": {"embedding": "BAAI/bge-small-en-v1.5", "reranker": "…", "generate": "…", "check": "…"},
  "prompts": {"generate": "3f9a1c0e2b7d", "verify": "a81c44e0f913", "guard": "…"},
  "thresholds": {"relevance": 0.0, "borderline_band": [0.0, 0.0]},
  "mode": "summary",
  "code_commit": "abc1234",
  "generated_at": "2026-12-10T14:03:22+05:30"
}
```

Replaying a theme with the same receipt values must give identical mentioned / not-mentioned decisions; this is an automated test (*edgecases.md EC-ADV-09*).
