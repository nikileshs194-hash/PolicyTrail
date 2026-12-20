"""Precompute the answers for the curated themes so a weak host serves them instantly.

    python scripts/prewarm.py [--modes extractive,llm]      (stop the server first: Qdrant allows one process)

Writes data/cache/prewarmed.json. Resumable: finished (theme, mode) pairs are kept. An answer is stored as
"llm" only if every summary really came from the LLM and passed the checks (quota problems never get
saved as AI answers).
"""
import argparse
import json
import os
import time

os.environ["POLICYTRAIL_NO_PREWARM"] = "1"  # always recompute here
os.environ.pop("PORT", None)  # run the full path, not the weak-host shortcut

from policytrail.online.expand import load_themes
from policytrail.online.factory import build_service
from policytrail.online.service import PREWARM_FILE
from policytrail.settings import DATA_DIR, load_settings

ap = argparse.ArgumentParser()
ap.add_argument("--modes", default="extractive,llm")
args = ap.parse_args()

svc = build_service(DATA_DIR, load_settings(), use_llm="llm" in args.modes)
version = svc.handle.version
entries = []
if PREWARM_FILE.exists():
    old = json.loads(PREWARM_FILE.read_text(encoding="utf-8"))["entries"]
    entries = [e for e in old if e["index_version"] == version]
done = {(e["canonical"], e["mode"]) for e in entries}
names = sorted({t.name for t in load_themes().values()})


def save() -> None:
    PREWARM_FILE.parent.mkdir(parents=True, exist_ok=True)
    PREWARM_FILE.write_text(json.dumps({"entries": entries}, ensure_ascii=False), encoding="utf-8")


for mode in args.modes.split(","):
    for name in names:
        if (name, mode) in done:
            continue
        t0 = time.time()
        out = svc.theme_timeline(name, "extractive" if mode == "extractive" else "auto")
        got = out["answer_mode"]
        ok = got == mode
        if ok:
            entries.append({"canonical": name, "mode": mode, "index_version": version, "value": out})
            save()
        print(f"{mode:10} {name:40} {'saved' if ok else 'SKIPPED (got ' + got + ')'} {time.time() - t0:5.1f}s", flush=True)
print("entries:", len(entries))
