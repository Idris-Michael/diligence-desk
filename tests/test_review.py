"""Lawyer review. Intent: a decision is recorded only when it says what the lawyer saw and, where the
evidence is thin or the value changes, why; once written it can't be changed in place, and any edit made
behind the database's back is detected by the hash chain."""

from __future__ import annotations

import json
import threading
from collections.abc import Iterator

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

from diligence_desk.review import Decision, ReviewError, check, latest, record, verify

QUOTED = [{"doc_id": "C05", "text": "governed by the law of Scotland", "verified": True}]
UNQUOTED = [{"doc_id": "C05", "text": "made up", "verified": False}]


def d(action: str = "accept", seen: str = "Scotland", **kw: object) -> Decision:
    base: dict[str, object] = {
        "run_id": "R1",
        "contract_id": "C05",
        "field": "governing_law",
        "action": action,
        "seen_value": seen,
        "reviewer": "a.solicitor",
    }
    return Decision.model_validate({**base, **kw})


# ── Rules (no database) ───────────────────────────────────────────────────────


def test_accept_keeps_the_current_value() -> None:
    assert check(d(), "Scotland", QUOTED, "Scotland") == "Scotland"


def test_accepting_an_unsupported_value_needs_a_reason() -> None:
    with pytest.raises(ReviewError, match="no verified quote"):
        check(d(), "Scotland", UNQUOTED, "Scotland")
    assert check(d(note="checked the signed copy"), "Scotland", UNQUOTED, "Scotland") == "Scotland"


def test_not_found_can_be_accepted_without_a_quote() -> None:
    assert check(d(seen="not_found"), "not_found", [], "not_found") == "not_found"


def test_edit_needs_a_new_value_and_a_reason() -> None:
    with pytest.raises(ReviewError, match="corrected value"):
        check(d("edit", note="x"), "Scotland", QUOTED, "Scotland")
    with pytest.raises(ReviewError, match="reason"):
        check(d("edit", new_value="England and Wales"), "Scotland", QUOTED, "Scotland")
    with pytest.raises(ReviewError, match="same as the current"):
        check(d("edit", new_value="Scotland", note="x"), "Scotland", QUOTED, "Scotland")
    out = check(d("edit", new_value=" England and Wales ", note="cl. 20"), "Scotland", QUOTED, "Scotland")
    assert out == "England and Wales"


def test_reject_needs_a_reason_and_leaves_no_value() -> None:
    with pytest.raises(ReviewError, match="reason"):
        check(d("reject"), "Scotland", QUOTED, "Scotland")
    assert check(d("reject", note="wrong contract"), "Scotland", QUOTED, "Scotland") is None


def test_a_stale_view_is_refused() -> None:
    # The lawyer saw the extracted value, but a colleague has since edited it.
    with pytest.raises(ReviewError, match="changed since you opened it"):
        check(d(seen="Scotland"), "Scotland", QUOTED, "England and Wales")


def test_a_rejected_field_cannot_be_accepted_only_edited() -> None:
    with pytest.raises(ReviewError, match="rejected"):
        check(d(seen=""), "Scotland", QUOTED, None)


# ── Database (append-only table, hash chain) ──────────────────────────────────

pg = pytest.mark.integration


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


@pg
def test_decisions_chain_and_the_latest_is_the_state(run: Engine) -> None:
    first = record(run, d())
    second = record(run, d("edit", new_value="England and Wales", note="cl. 20 governs"))
    assert second["prev_hash"] == first["hash"]
    state = latest(run, "R1")[("C05", "governing_law")]
    assert state["final_value"] == "England and Wales" and state["action"] == "edit"
    assert verify(run) == (True, "chain intact", 2)


@pg
def test_unknown_field_is_refused(run: Engine) -> None:
    with pytest.raises(ReviewError, match="not in run"):
        record(run, d(field="exclusivity"))


@pg
@pytest.mark.parametrize("sql", ["update review_decisions set note = 'x'", "delete from review_decisions"])
def test_the_table_refuses_changes_in_place(run: Engine, sql: str) -> None:
    record(run, d())
    with pytest.raises(DBAPIError, match="append-only"), run.begin() as conn:
        conn.execute(text(sql))


@pg
def test_an_edit_behind_the_trigger_is_detected(run: Engine) -> None:
    record(run, d())
    record(run, d("reject", seen="Scotland", note="wrong"))
    with run.begin() as conn:  # a superuser can switch the trigger off; the chain still tells
        conn.execute(text("alter table review_decisions disable trigger review_decisions_no_change"))
        conn.execute(
            text(
                "update review_decisions set reviewer = 'someone.else' where seq = (select min(seq) from review_decisions)"
            )
        )
        conn.execute(text("alter table review_decisions enable trigger review_decisions_no_change"))
    ok, message, _ = verify(run)
    assert not ok and "contents changed" in message


@pg
def test_concurrent_reviewers_never_fork_the_chain(run: Engine) -> None:
    # Many writers at once: the advisory lock makes each append see the one before it.
    errors: list[Exception] = []

    def write(i: int) -> None:
        try:
            record(run, d(seen="Scotland", note=f"seen by reviewer {i}", reviewer=f"r{i}"))
        except ReviewError:
            pass  # a stale view is a correct refusal, not a fork
        except Exception as exc:
            errors.append(exc)

    threads = [threading.Thread(target=write, args=(i,)) for i in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    ok, _, n = verify(run)
    assert ok and n == 8


@pg
def test_api_records_a_decision_and_refuses_a_bad_one(run: Engine) -> None:
    from fastapi.testclient import TestClient

    from diligence_desk.api import create_app
    from diligence_desk.config import Settings

    client = TestClient(create_app(Settings(_env_file=None, otel_exporter_otlp_endpoint=None), engine=run))
    body = d("edit", new_value="England and Wales").model_dump()
    bad = client.post("/api/review", json=body)
    assert bad.status_code == 422 and "reason" in bad.json()["detail"]
    ok = client.post("/api/review", json={**body, "note": "cl. 20"})
    assert ok.json()["decision"]["final_value"] == "England and Wales"
    field = next(
        f for f in client.get("/api/schedule?run=R1").json()["fields"] if f["field"] == "governing_law"
    )
    assert field["decision"]["action"] == "edit"
    assert client.get("/api/review/verify").json() == {
        "intact": True,
        "message": "chain intact",
        "entries": 1,
    }
    assert client.get("/api/review/log?run=R1").json()["entries"][0]["note"] == "cl. 20"
