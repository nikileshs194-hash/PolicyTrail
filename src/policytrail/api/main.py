"""FastAPI app: ``POST /api/timeline`` (Phase 5), paragraph lookup, atlas, health.

The service is built once at start-up (index, models, Groq clients) and shared by all requests.
"""

from __future__ import annotations

import json
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from ..online import insights
from ..online.service import TimelineService
from ..settings import DATA_DIR, ROOT

UI_DIST = ROOT / "src" / "policytrail" / "api" / "static"

MAX_QUESTION_CHARS = 200


class FeedbackRequest(BaseModel):
    question: str = Field("", max_length=MAX_QUESTION_CHARS)
    theme: str | None = Field(None, max_length=120)
    helpful: bool
    note: str = Field("", max_length=300)


class TimelineRequest(BaseModel):
    theme: str = Field(..., max_length=MAX_QUESTION_CHARS, description="theme or question")
    mode: str = Field("auto", pattern="^(auto|extractive)$")


def _order(service: TimelineService) -> list[str]:
    seen: dict[str, int] = {}
    for p in service.handle.paragraphs:
        seen.setdefault(p["speech_id"], p["order"])
    return sorted(seen, key=seen.get)


def create_app(service: TimelineService, limiter=None, data_dir: Path = DATA_DIR,
               ui_dir: Path | None = UI_DIST) -> FastAPI:
    app = FastAPI(title="PolicyTrail", version="0.5.0")
    app.state.service = service

    @app.get("/api/health")
    def health() -> dict:
        return {"status": "ok", "index_version": service.handle.version,
                "speeches": len(service.handle.speech_ids()),
                "generation": "groq" if service.gen_client else "extractive only"}

    @app.post("/api/timeline")
    def timeline(req: TimelineRequest, request: Request):
        client_id = request.client.host if request.client else "unknown"
        if limiter is not None:
            retry = limiter.check(client_id, cached=service.would_hit_cache(req.theme, req.mode))
            if retry is not None:
                return JSONResponse(
                    status_code=429, headers={"Retry-After": str(int(retry) + 1)},
                    content={"status": "rate_limited",
                             "message": f"Too many requests. Please try again in {int(retry) + 1} seconds."})
        return service.answer(req.theme, req.mode)

    @app.get("/api/paragraph/{speech_id}/{para_no}")
    def paragraph(speech_id: str, para_no: int) -> dict:
        p = service.paragraph(speech_id, para_no)
        if p is None:
            raise HTTPException(
                status_code=404,
                detail=f"No paragraph {para_no} in speech '{speech_id}'. Nothing is shown for references "
                       "that do not exist in the speeches.")
        return p

    @app.post("/api/feedback")
    def feedback(req: FeedbackRequest, request: Request):
        client_id = request.client.host if request.client else "unknown"
        if limiter is not None and limiter.check(client_id, cached=True) is not None:
            return JSONResponse(status_code=429, content={"status": "rate_limited",
                                                          "message": "Too many requests."})
        insights.save_feedback(data_dir / "feedback.jsonl", insights.feedback_entry(
            req.question, req.theme, req.helpful, req.note, service.handle.version))
        return {"status": "saved"}

    @app.get("/api/schemes")
    def schemes() -> dict:
        if not hasattr(service, "_scheme_rows"):
            service._scheme_rows = insights.scheme_graph(service.graph, _order(service))
        return {"index_version": service.handle.version, "schemes": service._scheme_rows}

    @app.get("/api/new-terms")
    def new_terms() -> dict:
        if not hasattr(service, "_new_terms"):
            service._new_terms = insights.new_terms(service.handle.paragraphs, _order(service))
        return {"index_version": service.handle.version, "terms": service._new_terms}

    @app.get("/api/atlas")
    def atlas() -> dict:
        return service.atlas()

    @app.get("/api/evaluation")
    def evaluation() -> dict:
        """Last measured accuracy and guardrail results, read from eval/results/*.json (never invented)."""
        out: dict = {"index_version": service.handle.version}
        for key, name in (("retrieval", "retrieval.json"), ("guardrails", "guardrails.json"),
                          ("live_llm", "live_llm.json")):
            f = ROOT / "eval" / "results" / name
            out[key] = json.loads(f.read_text(encoding="utf-8")) if f.exists() else None
        return out

    @app.get("/api/themes")
    def themes() -> dict:
        seen: dict[str, dict] = {}
        for entry in service.themes.values():
            seen.setdefault(entry.name, {"name": entry.name, "aliases": entry.aliases})
        return {"themes": list(seen.values())}

    @app.get("/api/speeches")
    def speeches() -> dict:
        meta = service.handle.meta
        out = []
        for sid in service.handle.speech_ids():
            first = service._by_key.get((sid, 1), None)
            out.append({"speech_id": sid, "label": first["label"] if first else sid,
                        "date": first.get("date") if first else None,
                        "order": first["order"] if first else 0,
                        "paragraphs": meta.get("counts", {}).get(sid),
                        "sha256": meta.get("speech_pdf_sha256", {}).get(sid)})
        return {"index_version": service.handle.version, "speeches": sorted(out, key=lambda s: s["order"])}

    @app.get("/api/source/{speech_id}/{sha}.pdf")
    def source(speech_id: str, sha: str):
        known = service.handle.meta.get("speech_pdf_sha256", {})
        if known.get(speech_id) != sha:       # only the indexed PDFs, never an arbitrary path
            raise HTTPException(status_code=404, detail="No such source document.")
        path = data_dir / "raw" / speech_id / f"{sha}.pdf"
        if not path.exists():
            raise HTTPException(status_code=404, detail="The original PDF is not stored on this server.")
        return FileResponse(path, media_type="application/pdf",
                            headers={"Content-Disposition": f'inline; filename="{speech_id}.pdf"'})

    if ui_dir is not None and (ui_dir / "index.html").exists():
        assets = ui_dir / "assets"
        if assets.exists():
            app.mount("/assets", StaticFiles(directory=assets), name="assets")

        @app.get("/{path:path}", include_in_schema=False)
        def spa(path: str):
            if path.startswith("api/"):
                raise HTTPException(status_code=404, detail="Not found")
            candidate = (ui_dir / path).resolve()
            if path and candidate.is_file() and ui_dir.resolve() in candidate.parents:
                return FileResponse(candidate)
            return FileResponse(ui_dir / "index.html")

    return app
