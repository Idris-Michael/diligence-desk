"""HTTP API: health, the diligence schedule of an extraction run with lawyer decisions, the review log,
and cited question answering."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import asdict
from typing import Any

import structlog
import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy import Engine
from sqlalchemy.exc import SQLAlchemyError

from diligence_desk import __version__
from diligence_desk.config import Settings, get_settings
from diligence_desk.db import get_engine, ping
from diligence_desk.qa import QAResult
from diligence_desk.review import Decision
from diligence_desk.telemetry import setup_tracing

log = structlog.get_logger()

Asker = Callable[[str], QAResult]
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def _decision(entry: dict[str, Any] | None) -> dict[str, Any] | None:
    if entry is None:
        return None
    keys = ("seq", "ts", "action", "final_value", "reviewer", "note", "hash")
    return {k: entry[k] for k in keys}


class AskRequest(BaseModel):
    question: str = Field(min_length=3, max_length=500)


def default_asker(settings: Settings, engine: Engine) -> Asker:
    """Retrieve in code, then the cited QA agent. Built on first use so the API starts without the CLI."""
    from diligence_desk.embed import make_embedder
    from diligence_desk.flows import make_model
    from diligence_desk.qa import answer_question, make_agent, schedule_passages
    from diligence_desk.report import ExportRefused, load
    from diligence_desk.search import search

    embedder = make_embedder(settings)
    agent = make_agent(make_model(settings.qa_model))

    def ask(question: str) -> QAResult:
        # qa-v2: approved schedule rows let cross-contract questions see every contract, not only the top 5.
        # Loaded per question because lawyers approve fields while the API runs.
        try:
            schedule = schedule_passages(load(engine).approved)
        except ExportRefused as e:
            log.warning("ask.schedule_skipped", reason=str(e))
            schedule = None
        return answer_question(agent, question, search(engine, embedder, question, limit=5), schedule)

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
        from diligence_desk.review import latest

        decisions = latest(db(), run_id)
        return {
            "run": {
                k: str(v) for k, v in meta.items() if k in ("id", "model", "prompt_version", "finished_at")
            },
            "fields": [
                {**f.model_dump(mode="json"), "decision": _decision(decisions.get((f.contract_id, f.field)))}
                for f in fields
            ],
        }

    @app.post("/api/review")
    def review(body: Decision) -> dict[str, Any]:
        from diligence_desk.review import ReviewError, record

        try:
            entry = record(db(), body)
        except ReviewError as exc:
            raise HTTPException(422, str(exc)) from exc
        log.info("review", action=body.action, contract=body.contract_id, field=body.field)
        return {"decision": _decision(entry)}

    @app.get("/api/review/log")
    def review_log(run: str | None = None) -> dict[str, Any]:
        from diligence_desk.review import log as review_entries

        return {
            "entries": [
                {k: str(v) if k == "seq" else v for k, v in e.items()} for e in review_entries(db(), run)
            ]
        }

    @app.get("/api/export.{fmt}")
    def export(fmt: str, run: str = "latest") -> Response:
        from diligence_desk.report import ExportRefused, load, to_docx, to_xlsx

        writers = {"xlsx": (to_xlsx, XLSX), "docx": (to_docx, DOCX)}
        if fmt not in writers:
            raise HTTPException(404, "export as .xlsx or .docx")
        try:
            report = load(db(), run)
        except ExportRefused as exc:
            raise HTTPException(409, str(exc)) from exc
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        write, media = writers[fmt]
        name = f"red-flags_{report.run_id}.{fmt}"
        return Response(
            write(report), media_type=media, headers={"Content-Disposition": f'attachment; filename="{name}"'}
        )

    @app.get("/api/review/verify")
    def review_verify() -> dict[str, Any]:
        from diligence_desk.review import verify

        ok, message, n = verify(db())
        return {"intact": ok, "message": message, "entries": n}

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
