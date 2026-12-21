"""One Postgres + pgvector container and one Prefect test harness for every integration test."""

from __future__ import annotations

import json
import os
import shutil
from collections.abc import Iterator

import pytest
from prefect.testing.utilities import prefect_test_harness
from sqlalchemy import Engine, create_engine, text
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


QUOTED = [{"doc_id": "C05", "text": "governed by the law of Scotland", "verified": True}]


@pytest.fixture
def run(engine: Engine) -> Iterator[Engine]:
    with engine.begin() as conn:
        conn.execute(text("alter table review_decisions disable trigger review_decisions_no_truncate"))
        conn.execute(text("truncate review_decisions"))
        conn.execute(text("alter table review_decisions enable trigger review_decisions_no_truncate"))
        conn.execute(text("delete from extractions where run_id = 'R1'"))
        conn.execute(text("delete from extraction_runs where id = 'R1'"))
        conn.execute(
            text(
                "insert into documents (id, file_name, sha256, format, title, pages, ocr_pages) values "
                "('C05', 'C05.pdf', repeat('0', 64), 'pdf', 'Supply Agreement', 1, 0) on conflict do nothing"
            )
        )
        conn.execute(text("insert into extraction_runs (id, model, prompt_version) values ('R1', 'm', 'v')"))
        conn.execute(
            text(
                "insert into extractions (run_id, contract_id, field, value, confidence, status, reasons, "
                "quotes) values ('R1', 'C05', 'governing_law', 'Scotland', 'medium', 'needs_review', "
                "'[\"confidence_medium\"]', cast(:q as jsonb))"
            ),
            {"q": json.dumps(QUOTED)},
        )
    yield engine
