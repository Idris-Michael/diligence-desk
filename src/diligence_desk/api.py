"""HTTP API: health, the diligence schedule of an extraction run, and cited question answering."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import asdict
from typing import Any

import structlog
import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import Engine
from sqlalchemy.exc import SQLAlchemyError

from diligence_desk import __version__
from diligence_desk.config import Settings, get_settings
from diligence_desk.db import get_engine, ping
from diligence_desk.qa import QAResult
from diligence_desk.telemetry import setup_tracing

log = structlog.get_logger()

Asker = Callable[[str], QAResult]


class AskRequest(BaseModel):
    question: str = Field(min_length=3, max_length=500)


def default_asker(settings: Settings, engine: Engine) -> Asker:
    """Retrieve in code, then the cited QA agent. Built on first use so the API starts without the CLI."""
    from diligence_desk.embed import make_embedder
    from diligence_desk.flows import make_model
    from diligence_desk.qa import answer_question, make_agent
    from diligence_desk.search import search

    embedder = make_embedder(settings)
    agent = make_agent(make_model(settings.qa_model))

    def ask(question: str) -> QAResult:
        return answer_question(agent, question, search(engine, embedder, question, limit=5))

    return ask


def create_app(
    settings: Settings | None = None, engine: Engine | None = None, asker: Asker | None = None
) -> FastAPI:
    settings = settings or get_settings()
    app = FastAPI(title="Diligence Desk", version=__version__)
    state: dict[str, Asker] = {"ask": asker} if asker else {}

    def db() -> Engine:
        return engine or get_engine()

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/readyz")
    def readyz() -> JSONResponse:
        try:
            ping(db())
        except (SQLAlchemyError, RuntimeError) as exc:
            # Fail loud in the log, but don't leak connection details to the caller.
            log.warning("readyz.db_unreachable", error=type(exc).__name__)
            return JSONResponse({"status": "unavailable", "db": "unreachable"}, status_code=503)
        return JSONResponse({"status": "ready", "db": "ok"})

    @app.get("/api/schedule")
    def schedule(run: str = "latest") -> dict[str, Any]:
        from diligence_desk.results import load_run, resolve_run

        try:
            run_id = resolve_run(db(), run)
            meta, fields = load_run(db(), run_id)
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        return {
            "run": {
                k: str(v) for k, v in meta.items() if k in ("id", "model", "prompt_version", "finished_at")
            },
            "fields": [f.model_dump(mode="json") for f in fields],
        }

    @app.post("/api/ask")
    def ask(body: AskRequest) -> dict[str, Any]:
        if "ask" not in state:
            state["ask"] = default_asker(settings, db())
        result = state["ask"](body.question)
        log.info("ask", claims=len(result.claims), dropped=len(result.dropped))
        out = asdict(result)
        out["shown"] = result.shown
        return out

    setup_tracing(app, settings)
    return app


def main() -> None:
    settings = get_settings()
    uvicorn.run(create_app(settings), host=settings.api_host, port=settings.api_port)
