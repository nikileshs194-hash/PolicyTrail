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
