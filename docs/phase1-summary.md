# Phase 1 — Load and clean the data: what was built and how to explain it

**Done 8 December 2026.** Maps to *implementation.md* Phase 1 and *architecture.md* §4 (acquisition) and §5 stages 1–2 (parse, clean).

## 1. In one minute

> Phase 1 turns the official PDFs into **trustworthy, cleaned text with page numbers**, and keeps them up to date automatically. A *sync* module checks the Ministry of Finance site politely, detects new or changed speeches by **content hash** (not by date or URL), validates every PDF, and records everything in a **manifest**. An *ingest* module then parses each PDF into visual lines, removes page numbers and headers, repairs broken encodings and split words, and writes one JSONL file per speech. It was tested with fake HTTP for every failure case in the plan, and then run against the real site and the six real PDFs.

## 2. What exists now

| Piece | File | Job |
|---|---|---|
| Manifest | `sync/manifest.py` → `data/manifest.json`, `data/sync_runs.jsonl` | Which speeches exist, which file is active, where it came from; atomic writes; six-speech seed with verified URLs and inventory hashes |
| Polite HTTP | `sync/http.py` | Honest user-agent, 2 s delay, 3 retries with back-off on timeout/5xx, **403 never retried or bypassed** |
| Discovery | `sync/discover.py` | Finds speech PDF links; ignores Word files and other budget documents; reads the fiscal year from a link |
| Change detection | `sync/detect.py` | Cheap HEAD comparison (ETag → Last-Modified → size); hash decides after download |
| Validation + identity | `sync/download.py` | Size, `%PDF`, content type, opens, ≥ pages, ≥ text, **title page** gives speech id, kind, year and date |
| Sync engine | `sync/engine.py` | The whole run: lock, inbox, discover, HEAD, download, classify (new / updated / same / unchanged), `--dry-run`, `--import-local` |
| Parse | `ingest/parse.py` | PDF → visual lines with page, position, font size, bold flags |
| Clean | `ingest/clean.py` | Page numbers, running headers, encodings, hyphenation |
| Pipeline | `ingest/pipeline.py` | Incremental, deterministic cleaning → `data/processed/<id>.lines.jsonl` + `clean_report.md` |
| CLI | `cli.py` | `policytrail sync [--dry-run] [--import-local]`, `policytrail ingest [--force] [--speech ID]` |

## 3. Results (measured)

| Check | Result |
|---|---|
| Six PDFs imported to `data/raw/<speech_id>/<sha256>.pdf` | 6 new; SHA-256 of all six **matches the inventory** in the problem statement |
| Live `sync --dry-run` | 6 unchanged, **0 new, 0 updated**, nothing downloaded, 11 requests |
| Live `sync` (first real run) | 2 extra archive URLs downloaded once, both **identical by hash** to stored files → "same file again", 0 updated |
| Live `sync` (second run) | **0 downloads**, 9 requests (2 pages + 6 HEAD + 1 next-year probe) |
| Cleaned lines | 1,115 / 1,624 / 692 / 1,748 / 1,785 / 1,898 per speech; page numbers removed 31 / 53 / 28 / 57 / 55 / 60 |
| Highest paragraph number visible at a line start | 157 / 155 / 97 / 165 / 161 / 177, **equal to the expected counts** (this feeds Phase 2) |
| Tests | **82 pass**, ruff clean, 90% line coverage of the new code |

## 4. Design decisions you should be able to defend

1. **Identify a speech by its title page, not its URL or file name.** The site has inconsistent names and broken links. Live proof: during the build the per-year folder URL for 2024-25 started returning 404 while the archive URL worked, the reverse of what the survey found a day earlier, and another archive URL flipped from 404 to 200. The system coped because it relies on content, not URLs.
2. **Change detection by hash.** `Last-Modified` changes when a file is re-uploaded unchanged (Budget 2025-26: presented Feb 2025, file dated Nov 2025). So: HEAD is only a cheap pre-check; after a download the SHA-256 decides new / updated / same.
3. **Never break what works.** A failed run keeps the last good copy; superseded files are kept for audit; a 404 never deletes anything.
4. **Respect the site.** One visit per month, about 10–13 requests, 2 s apart, honest user-agent, **403 is a hard stop** (circuit breaker after two) with instructions to drop the PDF into `data/inbox/`. The system never tries to get around access controls.
5. **Window filter on the archive page.** The archive lists 94 speeches back to 1947. Only links whose fiscal year is inside the five-year window are considered; the rest are counted and skipped.
6. **Imported files learn server metadata.** Local files have no ETag/Last-Modified, so the first HEAD match is by size, then the record learns the server's values.
7. **Fidelity first when cleaning.** Original wording is kept. Rupee amounts are *not* rewritten (quotes must match exactly); `normalise_currency` exists for search-time use only. The only repairs are encoding bugs: the old speeches print the rupee sign as a backtick `` ` ``, which is repaired to `₹` (it is never a quote mark in these texts); PDF bullet glyphs become `•`.
8. **Split words: keep what the page shows.** I first dropped hyphens at line ends and the live output showed it was wrong ("largescale", "trustbased", "socalled"). These PDFs break lines only at spaces or at hyphens already in the text. So the hyphen is **kept** unless the speech itself contains the joined word and never the hyphenated one. Year ranges (`2021-` + `22`) and capitalised compounds (`North-` + `East`) are joined with the hyphen.
9. **Page numbers vs paragraph numbers.** A lone number in the page margin is a page number; "4." with a full stop is a paragraph number and is kept. Numbers in the middle of a page (table values) are never removed.
10. **Deterministic and incremental.** Same PDF → byte-identical output; unchanged speeches are skipped using the stored hash. The stats are saved so the report stays complete.
11. **Atomic everything.** Manifest written to a temp file then renamed; lock file prevents two runs overlapping; a corrupted or merge-conflicted manifest is a clear error, never guessed at.

## 5. Real findings from the data (good to mention)

- None of the six PDFs has a repeated running header or footer; the header/footer detector is generic and tested on synthetic input, but removed 0 lines here. Page numbers were the only margin noise.
- Page numbers sit at the **top** in the full budgets and at the **bottom** in the Interim budget.
- Older PDFs use the backtick as the rupee glyph (45, 120 and 63 repairs in 2022-23, 2023-24, 2024-25); Interim and 2026-27 use a real `₹`.
- A paragraph number such as `4.` is a separate text object on the same baseline as the text; the parser regroups spans into visual lines so "4. As mentioned…" is one line.
- Lines starting with `N.` are more numerous than paragraphs (e.g. 287 vs 161 in 2025-26): numbered list items. Phase 2 must use the "previous number + 1" rule (it is already planned).

## 6. Likely interview questions

**Q: Why not just download the six PDFs and be done?** The speeches change (re-uploads, new budget every February, an extra interim in election years), and the problem requires a monthly update. The sync module makes the dataset reproducible and auditable (hashes, manifest, run log) and the same code handles a new 2027-28 speech without changes.

**Q: How do you know a file is a new speech and not a re-upload?** Download, hash, read the title page. Same hash as the active file → same. Known speech id with a different hash → updated (old one kept as superseded). Unknown id → new, window rolls forward.

**Q: What if the website blocks you?** Stop after two 403s, keep the last good copy, report the error, and let a human drop the PDF into `data/inbox/`; the next run validates and ingests it like a download.

**Q: What validation do you do on a download?** Size 100 KB–20 MB, `%PDF` header, content type, opens in PyMuPDF, ≥ 20 pages, ≥ 20,000 characters (not a scan), recognisable title page with a date. Tests cover a 20-byte Word file, an HTML error page served as PDF, a wrong content type, a PDF with no text, and a PDF with the wrong title.

**Q: Why keep the old file when a speech is updated?** Citations in old answers must still resolve, and the audit trail shows exactly which file produced which answer.

**Q: How do you avoid hammering the government site?** 2-second delay, retries with exponential back-off only for timeouts and 5xx, about 10 requests a month, honest user-agent, only speech PDFs, archive links outside the window are never fetched.

**Q: How did you test it without the internet?** `responses` fakes the website; a `FakeSite` routes any URL to a status, headers and body, and synthetic PDFs are generated with PyMuPDF. Every scenario in the plan has a test. A second layer of tests runs on the six real PDFs (hashes, page counts, no page-number lines, paragraph numbers visible).

**Q: What was the hardest bug?** The hyphen handling: my first rule assumed typesetter hyphenation and glued compound words together. I found it by inspecting real output, changed the rule to "keep what the page shows unless the document proves otherwise", and added tests for both cases.

**Q: What does not work yet or is a known limit?** Annexure tables are still in the line stream (Phase 2 removes them); scanned PDFs are rejected (OCR is out of scope); the monthly schedule itself is Phase 9 (GitHub Actions) — Phase 1 provides the command it will run; the real Groq-dependent parts start in Phase 4–5.

## 7. How to demo it

```powershell
policytrail sync --dry-run        # checks the site, downloads nothing, writes nothing
policytrail sync                  # real run; second run downloads nothing
policytrail ingest                # cleans changed speeches; second run says "unchanged"
Get-Content data\processed\clean_report.md
pytest -q                         # 82 tests
```

## 8. Hand-off to Phase 2

`data/processed/<speech_id>.lines.jsonl` — one JSON object per clean line: `page`, `page_end`, `y`, `x0`, `size`, `bold`, `lead_bold`, `text`. `lead_bold` marks a bold first word such as the paragraph number; `page_end` > `page` marks a line joined across a page break. Phase 2 segments these into numbered paragraphs.
