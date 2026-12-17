"""The ingest flow against a real Postgres + pgvector: re-running must be safe and cheap, a changed
file must replace its old version whole, and one bad file must be reported without blocking the rest."""

from __future__ import annotations

import os
import shutil
from collections.abc import Iterator
from pathlib import Path

import pytest
from docx import Document
from prefect.testing.utilities import prefect_test_harness
from sqlalchemy import Engine, create_engine, text
from testcontainers.community.postgres import PostgresContainer

from diligence_desk import config, db
from diligence_desk.embed import HashEmbedder
from diligence_desk.flows import ingest_room
from diligence_desk.store import migrate, vector_literal

pytestmark = pytest.mark.integration

GOV = "This Agreement is governed by the law of Scotland and the courts of Scotland have exclusive jurisdiction."


@pytest.fixture(scope="module")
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


def _docx(path: Path, *lines: str) -> None:
    d = Document()
    for ln in lines:
        d.add_paragraph(ln)
    d.save(str(path))


@pytest.fixture
def room(tmp_path: Path) -> Path:
    _docx(
        tmp_path / "C01_Supply.docx",
        "SUPPLY AGREEMENT",
        "1. TERM",
        "1.1 This Agreement starts on the Effective Date and continues for three years.",
        "2. GOVERNING LAW",
        f"2.1 {GOV}",
    )
    _docx(
        tmp_path / "C01-A1_Deed-of-Amendment.docx",
        "DEED OF AMENDMENT",
        "1. AMENDMENT",
        "1.1 Clause 1.1 of the Agreement is amended so that it continues for five years.",
    )
    return tmp_path


def _count(engine: Engine, sql: str) -> int:
    with engine.connect() as c:
        return int(c.execute(text(sql)).scalar_one())


def test_ingest_is_idempotent_and_replaces_changed_files(engine: Engine, room: Path) -> None:
    first = ingest_room(room=str(room), force=True)
    assert sorted(first.ingested) == ["C01", "C01-A1"] and not first.failed
    chunks = _count(engine, "select count(*) from chunks")
    assert _count(engine, "select count(*) from documents where amends = 'C01'") == 1

    again = ingest_room(room=str(room))
    assert again.ingested == [] and sorted(again.skipped) == ["C01", "C01-A1"]
    assert _count(engine, "select count(*) from chunks") == chunks

    _docx(
        room / "C01-A1_Deed-of-Amendment.docx",
        "DEED OF AMENDMENT",
        "1. AMENDMENT",
        "1.1 Clause 1.1 is deleted and the Agreement ends on 31 December 2027 without renewal.",
    )
    changed = ingest_room(room=str(room))
    assert changed.ingested == ["C01-A1"]
    with engine.connect() as c:
        texts = [r[0] for r in c.execute(text("select text from chunks where doc_id = 'C01-A1'"))]
    assert any("31 December 2027" in t for t in texts) and not any("five years" in t for t in texts)


def test_a_bad_file_is_reported_and_the_rest_still_load(engine: Engine, room: Path) -> None:
    (room / "notes_final_v2.docx").write_bytes(b"not a data-room file")
    report = ingest_room(room=str(room), force=True, fail_on_error=False)
    assert (
        list(report.failed) == ["notes_final_v2.docx"]
        and "index number" in report.failed["notes_final_v2.docx"]
    )
    assert sorted(report.ingested) == ["C01", "C01-A1"]
    with pytest.raises(RuntimeError, match="1 file"):
        ingest_room(room=str(room), force=True)


def test_vector_and_keyword_indexes_find_the_governing_law_clause(engine: Engine, room: Path) -> None:
    ingest_room(room=str(room), force=True)
    q = vector_literal(HashEmbedder().query("governed by the law of Scotland"))
    with engine.connect() as c:
        by_vector = c.execute(
            text("select heading from chunks order by embedding <=> cast(:q as vector) limit 1"), {"q": q}
        ).scalar_one()
        by_keyword = c.execute(
            text("select heading from chunks where tsv @@ plainto_tsquery('english', :q)"),
            {"q": "Scotland jurisdiction"},
        ).scalar_one()
    assert by_vector == by_keyword == "2. GOVERNING LAW"


def test_a_flaky_embedder_is_retried_and_the_run_completes(
    engine: Engine, room: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import diligence_desk.flows as flows

    calls = {"n": 0}

    class Flaky(HashEmbedder):
        def documents(self, texts: list[str]) -> list[list[float]]:
            calls["n"] += 1
            if calls["n"] <= 2:  # Ollama timing out twice on a busy laptop
                raise TimeoutError("embed timed out")
            return super().documents(texts)

    monkeypatch.setattr(flows, "make_embedder", lambda _settings: Flaky())
    monkeypatch.setattr(flows.embed_task, "retry_delay_seconds", [0, 0, 0])
    report = ingest_room(room=str(room), force=True)
    assert sorted(report.ingested) == ["C01", "C01-A1"] and not report.failed
    assert calls["n"] == 4  # two failures + one success for the first file, one call for the second
