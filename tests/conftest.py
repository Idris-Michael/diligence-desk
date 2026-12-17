"""One Postgres + pgvector container and one Prefect test harness for every integration test."""

from __future__ import annotations

import os
import shutil
from collections.abc import Iterator

import pytest
from prefect.testing.utilities import prefect_test_harness
from sqlalchemy import Engine, create_engine
from testcontainers.community.postgres import PostgresContainer

from diligence_desk import config, db
from diligence_desk.store import migrate


@pytest.fixture(scope="session")
def engine() -> Iterator[Engine]:
    if not shutil.which("docker"):
        pytest.skip("Docker not available")
    with PostgresContainer("pgvector/pgvector:pg18", driver="psycopg") as pg:
        url = pg.get_connection_url()
        os.environ.update({"DATABASE_URL": url, "EMBED_PROVIDER": "hash"})
        config.get_settings.cache_clear()
        db.get_engine.cache_clear()
        eng = create_engine(url)
        migrate(eng)
        with prefect_test_harness():
            yield eng
        eng.dispose()
    for key in ("DATABASE_URL", "EMBED_PROVIDER"):
        os.environ.pop(key, None)
    config.get_settings.cache_clear()
    db.get_engine.cache_clear()
