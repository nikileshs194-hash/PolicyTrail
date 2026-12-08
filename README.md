# PolicyTrail

Track a theme across five years of Union Budget speeches, with year + paragraph citations,
explicit "No mention" years, and no judgement of government performance.

Docs: [problem statement](docs/problem%20statement.md) · [architecture](docs/architecture.md) ·
[implementation plan](docs/implementation.md) · [edge cases](docs/edgecases.md)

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

## Deploy on Render

1. Push the repo to GitHub, then in Render choose **New > Blueprint** and select it (`render.yaml` is read automatically).
2. Set the secret `GROQ_API_KEY` in the service's Environment tab (without it the app runs in quotes-only mode).
3. The Docker image bundles the index, the built UI and both models; the service listens on Render's `$PORT`.
4. Health check: `/api/health`. Free plan: about 512 MB of memory (app peak measured at 398 MB); the service sleeps when idle.
