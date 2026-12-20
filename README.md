# PolicyTrail

Track a theme across five years of Union Budget speeches, with year + paragraph citations,
explicit "No mention" years, and no judgement of government performance.

Docs: [problem statement](docs/problem%20statement.md) · [architecture](docs/architecture.md) ·
[implementation plan](docs/implementation.md) · [edge cases](docs/edgecases.md)

## What you get on each answer

- **Ask about one speech.** "What did the 2025-26 budget say about nuclear energy?" shows just that speech, with a link to show all six.
- **Share and export.** Copy link, Markdown, copy as text, CSV for spreadsheets, print or save as PDF.
- **Year summaries** (`/year/2023-24` and so on, reached from the home page). An overview, cited major highlights, the biggest figures, the curated themes it covers and its longest sections. The highlights are written once by the AI with `python scripts/year_summaries.py` and saved in `data/cache/year_summaries.json`; each is kept only if its quote is word for word in the cited paragraph.
- **Scheme map** (`/schemes`), **theme atlas** (`/atlas`), dark mode and voice input.

## Setup (Windows PowerShell)

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
pip install -e . --no-deps
Copy-Item .env.example .env      # then put your GROQ_API_KEY in .env
```

## Check it works

```powershell
policytrail --help
pytest
ruff check .
```

`.env` is git-ignored and must never be committed.

## Deploy on Render (free plan, no Docker)

1. Push the repo to GitHub, then in Render choose **New > Blueprint** and select it (`render.yaml` is read automatically).
2. The build installs `requirements-render.txt` and downloads the two models; the service listens on Render's `$PORT`.
3. Add `GROQ_API_KEY` in Render's Environment tab. Every question is then analysed live: the paragraphs are retrieved
   and the AI writes and checks a fresh summary (10 to 30 s on the free plan, measured at 0.1 CPU and 512 MB).
   If live analysis passes `POLICYTRAIL_LIVE_BUDGET_S` (75 s) or Groq fails, a summary saved earlier is shown and says so.
   Without a key, or with `POLICYTRAIL_NO_LLM=1`, the app shows exact quotes only.
4. `POLICYTRAIL_LAZY_MODELS=1` keeps one model in memory at a time (measured peak 322 MB of the free plan's 512 MB).
5. Health check: `/api/health`. The free plan sleeps when idle; the first search after a pause is slower.

## Deploy on Hugging Face Spaces (free, recommended)

The `deploy/huggingface/` folder holds the two files a Space needs (`Dockerfile`, `README.md`). The Dockerfile clones this
repository at build time, installs the packages and downloads the models. A free CPU Space has 2 vCPU and 16 GB of memory.
Tested locally: first search about 4.6 s, repeat searches instant. Add `GROQ_API_KEY` under the Space's Settings > Secrets
for AI-written summaries; without it the app runs in quotes-only mode.
