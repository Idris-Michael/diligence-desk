"""The API must report "not ready" (503) rather than crash or hang when its database is missing,
so an orchestrator holds traffic back instead of routing lawyers to a broken service."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine

from diligence_desk.api import create_app
from diligence_desk.cli import main as cli_main
from diligence_desk.config import Settings


def _settings() -> Settings:
    return Settings(_env_file=None, database_url=None, otel_exporter_otlp_endpoint=None)


def test_healthz_is_ok_without_a_database() -> None:
    client = TestClient(create_app(_settings()))
    assert client.get("/healthz").json() == {"status": "ok"}


def test_readyz_is_503_when_the_database_refuses_connections() -> None:
    # Port 1 on loopback refuses immediately: no hang, no reliance on a real server.
    dead = create_engine("postgresql+psycopg://u@127.0.0.1:1/x", connect_args={"connect_timeout": 1})
    res = TestClient(create_app(_settings(), engine=dead)).get("/readyz")
    assert res.status_code == 503
    assert res.json() == {"status": "unavailable", "db": "unreachable"}
    assert "127.0.0.1" not in res.text  # connection details stay in the log


def test_readyz_is_503_when_database_url_is_unset(monkeypatch: pytest.MonkeyPatch) -> None:
    import diligence_desk.db as db

    monkeypatch.setattr(db, "get_settings", _settings)
    db.get_engine.cache_clear()
    res = TestClient(create_app(_settings())).get("/readyz")
    assert res.status_code == 503


def test_cli_without_a_command_prints_help_and_fails() -> None:
    assert cli_main([]) == 2


def test_ask_returns_only_checked_claims_and_the_text_shown() -> None:
    from diligence_desk.qa import CheckedClaim, QAResult

    kept = CheckedClaim(
        text="Capped at £2m.", passage="P11", quote="q" * 25, verified=True, source="C07 cl. 9"
    )
    gone = CheckedClaim(text="Invented.", passage="P12", quote="x" * 25, verified=False, source="C07 cl. 12")
    result = QAResult("What is the cap?", True, [kept], [gone], ["P11 (C07 cl. 9)"])
    client = TestClient(create_app(_settings(), asker=lambda q: result))
    body = client.post("/api/ask", json={"question": "What is the cap?"}).json()
    assert body["shown"] == "Capped at £2m."
    assert body["claims"][0]["source"] == "C07 cl. 9"
    assert body["dropped"][0]["verified"] is False


def test_ask_rejects_an_empty_question() -> None:
    client = TestClient(create_app(_settings(), asker=lambda q: pytest.fail("must not be called")))
    assert client.post("/api/ask", json={"question": ""}).status_code == 422
