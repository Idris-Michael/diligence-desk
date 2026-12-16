"""One engine per process. The schema arrives with the ingest step (Alembic migrations)."""

from __future__ import annotations

from functools import lru_cache

from sqlalchemy import Engine, create_engine, text

from diligence_desk.config import get_settings


@lru_cache
def get_engine() -> Engine:
    settings = get_settings()
    if not settings.database_url:
        raise RuntimeError("DATABASE_URL is not set: copy .env.example to .env (see README)")
    return create_engine(
        settings.database_url,
        pool_pre_ping=True,
        connect_args={"connect_timeout": settings.db_connect_timeout_s},
    )


def ping(engine: Engine) -> None:
    """Raise if the database cannot answer a trivial query."""
    with engine.connect() as conn:
        conn.execute(text("select 1"))
