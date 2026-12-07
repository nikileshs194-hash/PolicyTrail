# Memory with index + embedding model + re-ranker loaded

| Step | Resident memory (MB) |
|---|---:|
| process start | 123 |
| index loaded (paragraphs + BM25) | 157 |
| embedding model loaded + 1 query | 280 |
| Qdrant opened + 1 vector and 1 BM25 search | 298 |
| re-ranker loaded + 20 documents scored | 398 |

Peak **398 MB** against a budget of 400 MB (Render free instance ~512 MB): **within budget**.
