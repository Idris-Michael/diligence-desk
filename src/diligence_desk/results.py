"""Store and read extraction runs. One contract's fields are written in one transaction."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime

from sqlalchemy import Engine, text

from diligence_desk.extract import ContractResult, FieldResult, Status, VerifiedQuote


def start_run(engine: Engine, model: str, prompt_version: str) -> str:
    run_id = datetime.now(UTC).strftime("%Y%m%dT%H%M%S") + "-" + uuid.uuid4().hex[:6]
    with engine.begin() as conn:
        conn.execute(
            text("insert into extraction_runs (id, model, prompt_version) values (:id, :model, :pv)"),
            {"id": run_id, "model": model, "pv": prompt_version},
        )
    return run_id


def save_contract(engine: Engine, run_id: str, result: ContractResult) -> None:
    rows = [
        {
            "run_id": run_id,
            "contract_id": f.contract_id,
            "field": f.field,
            "value": f.value,
            "confidence": f.confidence,
            "status": f.status.value,
            "reasons": json.dumps(f.reasons),
            "quotes": json.dumps([q.model_dump() for q in f.quotes]),
        }
        for f in result.fields
    ]
    with engine.begin() as conn:
        conn.execute(
            text(
                "insert into extractions "
                "(run_id, contract_id, field, value, confidence, status, reasons, quotes) "
                "values (:run_id, :contract_id, :field, :value, :confidence, :status, "
                "cast(:reasons as jsonb), cast(:quotes as jsonb))"
            ),
            rows,
        )
        conn.execute(
            text(
                "update extraction_runs set contracts = contracts + 1, requests = requests + :rq, "
                "input_tokens = input_tokens + :it, output_tokens = output_tokens + :ot where id = :id"
            ),
            {"id": run_id, "rq": result.requests, "it": result.input_tokens, "ot": result.output_tokens},
        )


def finish_run(engine: Engine, run_id: str, failed: dict[str, str]) -> None:
    with engine.begin() as conn:
        conn.execute(
            text("update extraction_runs set finished_at = now(), failed = cast(:f as jsonb) where id = :id"),
            {"id": run_id, "f": json.dumps(failed)},
        )


def resolve_run(engine: Engine, run_id: str) -> str:
    """`latest` means the most recent finished run."""
    if run_id != "latest":
        return run_id
    with engine.connect() as conn:
        found = conn.execute(
            text(
                "select id from extraction_runs where finished_at is not null "
                "order by started_at desc limit 1"
            )
        ).scalar()
    if found is None:
        raise LookupError("no finished extraction run; run `ddesk extract` first")
    return str(found)


def load_run(engine: Engine, run_id: str) -> tuple[dict[str, object], list[FieldResult]]:
    with engine.connect() as conn:
        run = (
            conn.execute(text("select * from extraction_runs where id = :id"), {"id": run_id})
            .mappings()
            .first()
        )
        if run is None:
            raise LookupError(f"no extraction run {run_id}")
        rows = (
            conn.execute(
                text("select * from extractions where run_id = :id order by contract_id, id"), {"id": run_id}
            )
            .mappings()
            .all()
        )
    fields = [
        FieldResult(
            contract_id=r["contract_id"],
            field=r["field"],
            value=r["value"],
            confidence=r["confidence"],
            status=Status(r["status"]),
            reasons=r["reasons"],
            quotes=[VerifiedQuote(**q) for q in r["quotes"]],
        )
        for r in rows
    ]
    return dict(run), fields
