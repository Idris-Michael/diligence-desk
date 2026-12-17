"""The extract flow against a real Postgres: each run is kept whole, results read back as written,
and a contract that fails is recorded on the run without losing the others."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from docx import Document
from pydantic_ai.messages import ModelMessage, ModelResponse, ToolCallPart
from pydantic_ai.models.function import AgentInfo, FunctionModel
from sqlalchemy import Engine, text

from diligence_desk import flows
from diligence_desk.extract import Status
from diligence_desk.flows import extract_room, ingest_room
from diligence_desk.results import load_run, resolve_run

pytestmark = pytest.mark.integration

GOV = "This Agreement is governed by the law of England and Wales."


def _docx(path: Path, *lines: str) -> None:
    d = Document()
    for ln in lines:
        d.add_paragraph(ln)
    d.save(str(path))


@pytest.fixture(scope="module")
def room(engine: Engine, tmp_path_factory: pytest.TempPathFactory) -> Engine:
    folder = tmp_path_factory.mktemp("room")
    for cid in ("C50", "C51"):
        _docx(folder / f"{cid}_Licence.docx", "LICENCE AGREEMENT", "1. GOVERNING LAW", f"1.1 {GOV}")
    assert not ingest_room(room=str(folder), force=True).failed
    return engine


def _answer(info: AgentInfo) -> ModelResponse:
    found = {"value": "England and Wales", "quotes": [{"doc_id": "C50", "text": GOV}], "confidence": "high"}
    nf = {"value": "not_found", "quotes": [], "confidence": "high"}
    args: dict[str, Any] = {
        f: nf
        for f in (
            "change_of_control",
            "assignment",
            "exclusivity",
            "liability_cap",
            "liability_cap_text",
            "termination_for_convenience",
        )
    }
    return ModelResponse(
        parts=[
            ToolCallPart(
                info.output_tools[0].name,
                {**args, "governing_law": found, "instructions_in_documents": False},
            )
        ]
    )


def test_extract_run_is_stored_and_read_back(room: Engine, monkeypatch: pytest.MonkeyPatch) -> None:
    def fn(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        if "contract C51" in str(messages[0]):
            raise TimeoutError("claude CLI timed out")
        return _answer(info)

    monkeypatch.setattr(flows, "make_model", lambda name: FunctionModel(fn, model_name=name))
    report = extract_room(contracts=["C50", "C51"], model_name="scripted", fail_on_error=False)

    assert report.extracted == ["C50"] and "TimeoutError" in report.failed["C51"]
    assert resolve_run(room, "latest") == report.run_id
    run, fields = load_run(room, report.run_id)
    assert run["contracts"] == 1 and run["failed"] == {"C51": report.failed["C51"]}
    gov = next(f for f in fields if f.field == "governing_law")
    assert gov.status is Status.AUTO_OK and gov.quotes[0].verified
    with room.connect() as c:
        assert (
            c.execute(
                text("select count(*) from extractions where run_id = :r"), {"r": report.run_id}
            ).scalar()
            == 7
        )


def test_a_failed_contract_fails_the_flow_by_default(room: Engine, monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        raise TimeoutError("claude CLI timed out")

    monkeypatch.setattr(flows, "make_model", lambda name: FunctionModel(boom, model_name=name))
    with pytest.raises(RuntimeError, match="1 contract"):
        extract_room(contracts=["C51"], model_name="scripted")


def test_unknown_run_is_an_error(room: Engine) -> None:
    with pytest.raises(LookupError):
        load_run(room, "no-such-run")
