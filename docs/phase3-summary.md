# Phase 3 — Embedding and vector database: what was built and how to explain it

**Done 8 December 2026.** Maps to *implementation.md* Phase 3 and *architecture.md* §6 (index versions).

## 1. In one minute

> Phase 3 makes the 912 paragraphs searchable in two ways: **meaning** (a local embedding model, vectors stored in Qdrant) and **exact words** (one BM25 keyword index per speech). The index is built as a **versioned folder** (`v-YYYYMMDD-n`), checked (every paragraph has exactly one vector and one BM25 entry), and only then published by writing a one-line `ACTIVE` pointer. Embeddings are cached by content, so an unchanged paragraph is never embedded again, and a rollback is one command.

## 2. What exists now

| Piece | File | Job |
|---|---|---|
| Embeddings + cache | `index/embed.py` | `BAAI/bge-small-en-v1.5` via fastembed (ONNX, local, free); cache in `data/cache/embeddings.parquet` |
| Vector DB | `index/vectordb.py` | Qdrant embedded mode, collection `paragraphs`, cosine, payload filter on `speech_id` |
| Keyword index | `index/bm25.py` | One BM25 per speech; tokeniser keeps "PMKVY", "5G"; indexes section heading + text |
| Build | `index/build.py` | Reads `paragraphs.jsonl`, embeds only cache misses, builds in a temp folder, verifies counts, renames, publishes, prunes |
| Versions | `index/versions.py` | `ACTIVE` pointer, `publish`, `rollback`, `prune` (keep last 3, never the active one) |
| Loader (stub for Phase 4/API) | `index/loader.py` | Opens whichever version `ACTIVE` names |
| Memory check | `index/memory.py` | Loads index + embedder + re-ranker, records resident memory → `eval/memory_report.md` |
| CLI | `cli.py` | `policytrail index [--no-publish] [--force] [--rollback] [--status] [--memory]` |
| Sanity queries | `eval/sanity_queries.yaml` | 10 queries (4 exact names for BM25, 6 paraphrases for vectors) with expected paragraph |

## 3. Results (measured)

| Check | Result |
|---|---|
| Vectors / paragraphs / BM25 entries | **912 / 912 / 912**, per speech 157 / 155 / 165 / 97 / 161 / 177 |
| First build | 912 paragraphs embedded in about 100 s (CPU), index folder 4.6 MB, cache 2.5 MB |
| Re-run with no data change | "Unchanged", **0 embedded**, no new version |
| Forced rebuild | new version, **0 embedded** (all cache hits), identical hash list |
| Sanity queries | 10 / 10 expected paragraphs in the top 5 of their own speech |
| Memory, index + embedder + re-ranker loaded | **398 MB** peak (first try 492 MB, see below); budget 400 MB, Render free ~512 MB |
| Tests | **216 pass**, ruff clean, 92% coverage |

## 4. Design decisions you should be able to defend

1. **Two retrievers, not one.** Vectors find paraphrases ("tax holiday for cloud services" finds the data-centre paragraph); BM25 finds exact scheme names ("Makhana Board") that embeddings can blur. Phase 4 fuses them with RRF.
2. **One BM25 per speech.** Retrieval is per speech (a theme must get an answer or "No mention" for every year), so each speech has its own index and ranking needs no filter. The Qdrant side uses a payload filter on `speech_id` instead; tests prove searches never leak into another speech.
3. **Embed `context_text`, not `text`.** "Budget 2025-26 | Part A | Agriculture | Para 18 | …" gives a short paragraph its subject.
4. **Cache key = hash of model + `context_text`** (the plan said `text_hash`). `text_hash` alone would return a stale vector when only the section heading changes, and would survive a model change. Unused vectors are pruned on save so the cache cannot grow without bound.
5. **Build in a hidden folder, publish last.** The version is renamed into place only after the count checks pass; a failed build removes its temp folder and never touches `ACTIVE`. Tests cover a failing embedder and a count mismatch.
6. **Idempotent by content digest.** A SHA-256 over the model and every embedded text decides "unchanged" before the model is even loaded, so a monthly run with no new speech is instant and creates no version.
7. **Versions are folders; publish is a pointer.** Rollback is rewriting one line; the last 3 versions are kept (and committed to Git, which is the persistent store on the free stack).
8. **Qdrant ids are UUIDs derived from the paragraph id** (Qdrant allows only integers or UUIDs); the readable id stays in the payload.
9. **Low-memory ONNX settings** (`enable_cpu_mem_arena=False`, one thread, small re-rank batches) cut the peak from 492 MB to 398 MB. The big cost is the re-ranker (about +100 MB), then the embedder (+120 MB).

## 5. How Phase 3 connects to earlier phases

- **Phase 0:** model name, `keep_versions` and the paths come from `config/policytrail.yaml` and `Settings`; `requirements.txt` gained `pyarrow`, `psutil`, `numpy`.
- **Phase 1:** `version.json` records each speech's PDF SHA-256 from the manifest, so every index version traces back to exact source files.
- **Phase 2:** the only input is `paragraphs.jsonl` (checked for required fields and unique ids). Speeches that failed Phase 2 are simply absent, so they can never be indexed. `policytrail ingest` then `policytrail index` is the whole offline pipeline (the Phase 9 workflow will run both).
- **Phase 4 hand-off:** `load_active_index()` gives `paragraphs`, `by_id`, `keyword.search(speech_id, query, k)` and `vector_search(client, vec, speech_id, k)`. `LOW_MEMORY` and `RERANK_BATCH` in `embed.py` are meant to be reused for the re-ranker.

## 6. Honest findings

- **Memory margin is thin.** 398 MB is under the 400 MB goal but leaves little room for FastAPI, the Groq client and request handling. Phase 4/9 must re-measure with the app running; fallbacks are a smaller or quantised re-ranker, or loading the re-ranker only for the top 20 candidates on demand. The third-party "512 MB" limit for Render is still unconfirmed.
- The first run had the re-ranker at 492 MB; the arena/threads/batch settings were the fix, found by measuring rather than guessing.
- `pickle` is used for BM25 (as planned). It is only ever read from our own committed index, never from user input.
- Real scores look sensible: exact names score 10–20 in BM25 with the next hit 2–3 times lower; paraphrase queries put the right paragraph first with cosine 0.7–0.85 against 0.6–0.65 for the runner-up.

## 7. Likely interview questions

**Q: Why Qdrant and not a plain NumPy matrix for 912 vectors?** A NumPy matrix would work at this size; Qdrant gives the real vector-DB API with filters, persistence and a one-URL path to a hosted server, and the project explicitly demonstrates that stack. Embedded mode keeps it free and serverless.

**Q: Why not use the vector score alone?** Embeddings blur rare proper nouns. BM25 gets "Makhana Board" at rank 1 with a large margin. Together (RRF in Phase 4) they cover both exact and paraphrased wording.

**Q: How do you avoid re-embedding on the monthly run?** Content-addressed cache plus a content digest: unchanged text → zero model calls; a new speech embeds only its paragraphs.

**Q: What if the build is interrupted?** It writes into `.building-<version>`; the folder only gets its real name after verification, and `ACTIVE` changes last, so the live index is always a complete one.

**Q: How would you roll back?** `policytrail index --rollback` moves `ACTIVE` to the previous complete version (tested, including the loader following it).

**Q: Why is memory a concern?** Free hosting is about 512 MB and the service holds the index, an embedding model and a re-ranker. Measured 398 MB after tuning; I documented the thin margin and fallbacks.

## 8. How to demo it

```powershell
policytrail ingest                  # Phase 1 + 2
policytrail index                   # embeds, builds, publishes (second run: Unchanged, 0 embedded)
policytrail index --status
policytrail index --force --no-publish
policytrail index --rollback
policytrail index --memory          # writes eval\memory_report.md
pytest -q                           # 216 tests
```
