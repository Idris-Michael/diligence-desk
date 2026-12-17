"""Alembic runs online only, against DATABASE_URL (or a connection handed in by tests)."""

from __future__ import annotations

from alembic import context
from sqlalchemy import create_engine

from diligence_desk.config import get_settings

conn = context.config.attributes.get("connection")
if conn is not None:
    context.configure(connection=conn)
    with context.begin_transaction():
        context.run_migrations()
else:
    url = get_settings().database_url
    if not url:
        raise RuntimeError("DATABASE_URL is not set: copy .env.example to .env")
    with create_engine(url).connect() as connection:
        context.configure(connection=connection)
        with context.begin_transaction():
            context.run_migrations()
