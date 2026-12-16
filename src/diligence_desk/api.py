"""HTTP API. Review, search and export endpoints are added step by step; health comes first."""

from __future__ import annotations

import structlog
import uvicorn
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from sqlalchemy import Engine
from sqlalchemy.exc import SQLAlchemyError

from diligence_desk import __version__
from diligence_desk.config import Settings, get_settings
from diligence_desk.db import get_engine, ping
from diligence_desk.telemetry import setup_tracing

log = structlog.get_logger()


def create_app(settings: Settings | None = None, engine: Engine | None = None) -> FastAPI:
    settings = settings or get_settings()
    app = FastAPI(title="Diligence Desk", version=__version__)

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/readyz")
    def readyz() -> JSONResponse:
        try:
            ping(engine or get_engine())
        except (SQLAlchemyError, RuntimeError) as exc:
            # Fail loud in the log, but don't leak connection details to the caller.
            log.warning("readyz.db_unreachable", error=type(exc).__name__)
            return JSONResponse({"status": "unavailable", "db": "unreachable"}, status_code=503)
        return JSONResponse({"status": "ready", "db": "ok"})

    setup_tracing(app, settings)
    return app


def main() -> None:
    settings = get_settings()
    uvicorn.run(create_app(settings), host=settings.api_host, port=settings.api_port)
