"""Lawyer review of extracted fields: accept, edit or reject, each written to an append-only,
hash-chained log (ported from contract-review-pipeline's audit log to a Postgres table).

Code checks a decision before it is written:
- the field must exist in the run, and the decision must name the value the lawyer actually saw;
- an edit needs a new value and a reason; a reject needs a reason;
- accepting a found value that has no verified quote needs a reason, so "looks fine" is never the record
  for an unsupported answer.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field
from sqlalchemy import Connection, Engine, text

from diligence_desk.schedule import NOT_FOUND

GENESIS = "0" * 64
LOCK_KEY = 0x0DD5_0004  # advisory lock that serialises appends, so two writers never share a prev_hash
HASHED = (
    "ts",
    "run_id",
    "contract_id",
    "field",
    "action",
    "original_value",
    "final_value",
    "reviewer",
    "note",
)
Action = Literal["accept", "edit", "reject"]


class ReviewError(ValueError):
    """A decision that code refuses to record."""


class Decision(BaseModel):
    run_id: str
    contract_id: str
    field: str
    action: Action
    seen_value: str = Field(description="The value shown to the reviewer; stale views are refused")
    new_value: str | None = None
    reviewer: str = Field(min_length=1, max_length=64)
    note: str = Field(default="", max_length=2000)


def digest(entry: dict[str, object]) -> str:
    body = {k: entry[k] for k in (*HASHED, "prev_hash")}
    return hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _field(conn: Connection, d: Decision) -> dict[str, Any]:
    row = (
        conn.execute(
            text(
                "select value, quotes from extractions "
                "where run_id = :run and contract_id = :cid and field = :f"
            ),
            {"run": d.run_id, "cid": d.contract_id, "f": d.field},
        )
        .mappings()
        .first()
    )
    if row is None:
        raise ReviewError(f"{d.contract_id}.{d.field} is not in run {d.run_id}")
    return dict(row)


def current_value(conn: Connection, d: Decision, extracted: str) -> str | None:
    """The value as it stands now: the latest decision's final value, else what was extracted."""
    last = conn.execute(
        text(
            "select action, final_value from review_decisions where run_id = :run and contract_id = :cid "
            "and field = :f order by seq desc limit 1"
        ),
        {"run": d.run_id, "cid": d.contract_id, "f": d.field},
    ).first()
    return extracted if last is None else last.final_value


def check(d: Decision, extracted: str, quotes: list[dict[str, object]], current: str | None) -> str | None:
    """Return the final value to record, or raise ReviewError. Pure: no database."""
    note = d.note.strip()
    if d.seen_value != (current if current is not None else ""):
        raise ReviewError("the field changed since you opened it; reload and decide again")
    if d.action == "edit":
        new = (d.new_value or "").strip()
        if not new:
            raise ReviewError("an edit needs the corrected value")
        if new == current:
            raise ReviewError("the corrected value is the same as the current one; accept instead")
        if not note:
            raise ReviewError("an edit needs a reason")
        return new
    if d.action == "reject":
        if not note:
            raise ReviewError("a rejection needs a reason")
        return None
    if current is None:
        raise ReviewError("this field was rejected; edit it to give a value")
    verified = any(q.get("verified") for q in quotes)
    if current == extracted and extracted != NOT_FOUND and not verified and not note:
        raise ReviewError("no verified quote supports this value; say why you accept it")
    return current


def record(engine: Engine, d: Decision) -> dict[str, object]:
    with engine.begin() as conn:
        conn.execute(text("select pg_advisory_xact_lock(:k)"), {"k": LOCK_KEY})
        f = _field(conn, d)
        extracted = str(f["value"])
        current = current_value(conn, d, extracted)
        final = check(d, extracted, list(f["quotes"]), current)
        prev = conn.execute(text("select hash from review_decisions order by seq desc limit 1")).scalar()
        entry: dict[str, object] = {
            "ts": datetime.now(UTC).isoformat(timespec="milliseconds"),
            "run_id": d.run_id,
            "contract_id": d.contract_id,
            "field": d.field,
            "action": d.action,
            "original_value": extracted,
            "final_value": final,
            "reviewer": d.reviewer.strip(),
            "note": d.note.strip(),
            "prev_hash": prev or GENESIS,
        }
        entry["hash"] = digest(entry)
        seq = conn.execute(
            text(
                "insert into review_decisions (ts, run_id, contract_id, field, action, original_value, "
                "final_value, reviewer, note, prev_hash, hash) values (:ts, :run_id, :contract_id, :field, "
                ":action, :original_value, :final_value, :reviewer, :note, :prev_hash, :hash) returning seq"
            ),
            entry,
        ).scalar_one()
    return {"seq": seq, **entry}


def latest(engine: Engine, run_id: str) -> dict[tuple[str, str], dict[str, object]]:
    """Latest decision per field of a run."""
    with engine.connect() as conn:
        rows = conn.execute(
            text(
                "select distinct on (contract_id, field) * from review_decisions where run_id = :run "
                "order by contract_id, field, seq desc"
            ),
            {"run": run_id},
        ).mappings()
        return {(r["contract_id"], r["field"]): dict(r) for r in rows}


def log(engine: Engine, run_id: str | None = None, limit: int = 200) -> list[dict[str, object]]:
    sql = (
        "select * from review_decisions where cast(:run as text) is null or run_id = :run "
        "order by seq desc limit :n"
    )
    with engine.connect() as conn:
        return [dict(r) for r in conn.execute(text(sql), {"run": run_id, "n": limit}).mappings()]


def verify(engine: Engine) -> tuple[bool, str, int]:
    """Recompute the whole chain. Returns (intact, message, entries checked)."""
    prev, n = GENESIS, 0
    with engine.connect() as conn:
        for r in conn.execute(text("select * from review_decisions order by seq")).mappings():
            n += 1
            if r["prev_hash"] != prev:
                return False, f"entry {r['seq']}: chain broken (prev_hash does not match the entry before)", n
            if digest(dict(r)) != r["hash"]:
                return False, f"entry {r['seq']}: contents changed after writing", n
            prev = r["hash"]
    return True, "chain intact", n
