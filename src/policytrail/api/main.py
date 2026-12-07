"""FastAPI app: ``POST /api/timeline`` (Phase 5), paragraph lookup, atlas, health.

The service is built once at start-up (index, models, Groq clients) and shared by all requests.
"""

from __future__ import annotations

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from ..online.service import TimelineService

MAX_QUESTION_CHARS = 200


class TimelineRequest(BaseModel):
    theme: str = Field(..., max_length=MAX_QUESTION_CHARS, description="theme or question")
    mode: str = Field("auto", pattern="^(auto|extractive)$")


def create_app(service: TimelineService, limiter=None) -> FastAPI:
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

    @app.get("/api/atlas")
    def atlas() -> dict:
        return service.atlas()

    return app
