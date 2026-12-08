# Vector database comparison: Qdrant vs ChromaDB

**Measured 8 December 2026** on the project's own data. Short answer: **on this data the two are a tie (Qdrant 83.5, ChromaDB 83.1 out of 100).** Search accuracy is identical. ChromaDB is faster to query and build; Qdrant is much lighter to install and faster to update. Neither wins clearly, so the choice of Qdrant is defensible but was not proved by a benchmark.

## Why Qdrant was chosen (and what was *not* done)

The choice was made at planning time (`docs/implementation.md`, "Key implementation decisions"), **without a benchmark**. The reasons written down then:

- a real vector-database API with payload filters (`speech_id`), because retrieval runs per speech;
- embedded mode: a folder on disk, no server to run (free Render service has one process);
- the same code can point at Qdrant Cloud later by changing one URL;
- ~900 vectors is tiny, so raw speed was never the deciding factor.

ChromaDB was not tried then. This file is that missing comparison.

## What was tested

Both databases got **identical input**, exported from the live index:

| Item | Value |
|---|---|
| Vectors | 912 paragraphs, `BAAI/bge-small-en-v1.5`, 384 dimensions, cosine |
| Metadata | `id`, `speech_id`, `para_no`, `part`, `section` |
| Queries | The 30 gold themes, each as the plain-theme query and the expanded query (exactly as `online/retrieve.py` builds them) |
| Search | One search per speech (filter on `speech_id`), top 30 → 30 themes × 2 queries × 6 speeches = **360 searches**, each timed 5 times = **1,800 timed searches** per database |
| Reference | Exact brute-force cosine search in NumPy, used as the "right answer" for accuracy |
| Labels | The 313 gold paragraphs of `eval/gold.yaml` |
| Versions | Qdrant client 1.20.0 (embedded, the project's version), ChromaDB 1.5.9 (`PersistentClient`, HNSW, cosine), Python 3.12.10 |
| Isolation | Each database ran alone in its own process in a fresh virtual environment, so memory is not mixed |

## Results

| Measure | Qdrant | ChromaDB | Better |
|---|---:|---:|---|
| Vectors stored after build / reopen / update | 912 / 912 / 912 | 912 / 912 / 912 | tie |
| Recall@30 vs exact search | 1.0000 | 0.9999 | tie |
| Recall@8 vs exact search | 1.0000 | 1.0000 | tie |
| Top-1 result agrees with exact search | 100% | 100% | tie |
| Gold recall@8 (plain theme query) | 0.9457 | 0.9457 | tie |
| Gold recall@8 (expanded query) | 0.9297 | 0.9297 | tie |
| Filter leaks (result from another speech) | 0 | 0 | tie |
| Largest score difference from exact | 2e-7 | 7e-7 | tie |
| **Filtered search (per speech), mean / p95** | **22.3 / 23.7 ms** | **7.5 / 8.5 ms** | ChromaDB (3×) |
| Unfiltered search over all speeches, mean | 5.0 ms | 5.9 ms | similar |
| Build the index (912 vectors) | 4.9 s | 0.7 s | ChromaDB |
| Reopen the saved index (server start-up) | 0.14 s | 0.01 s | ChromaDB |
| Change, delete and re-add vectors | 0.033 s | 0.139 s | Qdrant (4×) |
| Memory added by the database (resident) | 75.8 MB | 70.8 MB | ChromaDB (slightly) |
| Index size on disk | 3.66 MB | 3.94 MB | similar |
| **Install size with dependencies** | **88 MB, 17 packages** | **377 MB, 81 packages** | Qdrant (4×) |
| Packages ChromaDB adds on top of the project's current install | 0 (already installed) | 43 packages, 197 MB | Qdrant |
| Second process opens the same folder | **refused** ("storage folder already accessed") | opened | trade-off, see below |

Accuracy detail: Qdrant's embedded mode compares against every vector, so it matches exact search by construction. ChromaDB uses an approximate (HNSW) index and still returned 99.99% of the exact top-30 items (a single item differed across all searches); the top 8 never changed, and the gold-set results are identical to the last digit. At 912 vectors the approximation costs nothing measurable.

## Score

Seven measured criteria, weights set by what matters to PolicyTrail (accuracy first, then the free 512 MB host). Each criterion gives the better database the full weight; the other gets weight × (better value ÷ its own value) for "smaller is better" measures.

| Criterion | Weight | Qdrant | ChromaDB |
|---|---:|---:|---:|
| Retrieval accuracy (recall@30 vs exact) | 25 | 25.0 | 25.0 |
| Per-speech filtered search speed | 10 | 3.4 | 10.0 |
| Build + reopen time | 5 | 0.7 | 5.0 |
| Update time | 5 | 5.0 | 1.2 |
| Memory added | 10 | 9.3 | 10.0 |
| Install size with dependencies | 10 | 10.0 | 2.3 |
| Index size on disk | 5 | 5.0 | 4.6 |
| **Total (of 70)** | **70** | **58.4** | **58.2** |
| **Scaled to 100** | | **83.5** | **83.1** |

**Result: a tie.** A 0.4-point gap is far inside the noise of a single laptop run, and weights are a judgement. Moving 5 points of weight from install size to query speed would flip the winner; the other way would widen Qdrant's lead.

## What it means for PolicyTrail

- **Search quality: no reason to prefer either.** Same paragraphs, same scores, same gold-set recall.
- **Speed: ChromaDB is faster, but it does not matter much.** Qdrant's filtered search costs about 15 ms more. PolicyTrail runs about 12 vector searches per theme (2 per speech), so that is roughly **0.1 to 0.2 s of the ~2.5 s** retrieval time, which is dominated by the re-ranker. Build time is a one-off monthly job.
- **Footprint: Qdrant wins clearly.** ChromaDB would add 43 packages and about 200 MB to the Docker image (including `kubernetes`, `aiohttp` and several OpenTelemetry packages a local app never uses). That matters on a free host with a small image and a 400 MB memory budget that is already 398 MB in use.
- **Memory: no real difference.** The database itself uses about 71 to 76 MB either way; the models are the big cost.
- **One process at a time (Qdrant).** Qdrant's embedded mode refuses a second process on the same folder. That protects the index from corruption, but it is why the tests cannot run while the server is up. ChromaDB opened the folder from a second process; concurrent writers were **not** tested, so that is not proof it is safe.
- **Growth path.** Both can run as a server (Qdrant server or Qdrant Cloud, Chroma server or Chroma Cloud). This was **not** tested here.

## Verdict

Keep Qdrant. It is not better at search, and ChromaDB is faster, but Qdrant is already installed, four times smaller to ship, and the speed difference is about a tenth of a second per question. Switching would save little and add 200 MB. ChromaDB would be the better pick only if the one-process-at-a-time rule keeps getting in the way, or if raw query speed ever became the bottleneck.

## Limits of this test

- **One run per database** on one Windows laptop (a repeat run was started and stopped). The filtered-search numbers are steady inside the run (p50 22.1 ms, p95 23.7 ms for Qdrant; 7.5 / 8.5 ms for ChromaDB), but timings from another machine will differ.
- **Tiny collection:** 912 vectors. At this size Qdrant's embedded mode does exact search and ChromaDB's HNSW index has no room to show its strength. Results do not say how either behaves at 100,000+ vectors.
- **Embedded modes only.** Qdrant server mode and Chroma server mode were not tested.
- **Not tested:** concurrent queries, concurrent writes, crash recovery, and Linux or the actual Render instance.
- **Memory** is the resident-memory change in a fresh process, including the client library, not a profile of the database alone.
- **Scores:** weights are the author's judgement. Features that are hard to measure (filter language, payload indexes, ecosystem, hosted options) are described above but not scored.
- **Method:** the benchmark script and raw JSON results are in a temporary working folder, not in the repository; the numbers above were copied from those results.
