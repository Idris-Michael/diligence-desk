"""Cross-contract QA eval: "which contracts ..." questions, scored on the contract ids an answer names
and backs with a verified claim. The gold set for each question is every contract whose answer-key value
(as amended) matches. v1 = clause retrieval only (top 5); v2 = the same plus the approved schedule."""

from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

QUESTIONS: tuple[tuple[str, str, str], ...] = (
    ("change_of_control", "consent_required",
     "Which contracts need the counterparty's consent for a change of control of the target?"),
    ("change_of_control", "termination_right",
     "Which contracts let the counterparty terminate on a change of control of the target?"),
    ("change_of_control", "notice_only", "Which contracts only require notice of a change of control?"),
    ("assignment", "prohibited", "Which contracts prohibit the target from assigning the contract?"),
    ("assignment", "free_to_affiliates", "Which contracts let the target assign freely within its group?"),
    ("assignment", "consent_required", "Which contracts need the other party's consent before assignment?"),
    ("exclusivity", "target_bound", "Which contracts put an exclusivity restriction on the target?"),
    ("exclusivity", "counterparty_bound", "Which contracts bind only the counterparty to exclusivity?"),
    ("liability_cap", "uncapped", "Which contracts have uncapped liability?"),
    ("termination_for_convenience", "either_party",
     "Which contracts let either party terminate for convenience?"),
    ("termination_for_convenience", "counterparty_only",
     "Which contracts let only the counterparty terminate for convenience?"),
    ("termination_for_convenience", "target_only",
     "Which contracts let only the target terminate for convenience?"),
)  # fmt: skip


@dataclass
class Scored:
    field: str
    value: str
    question: str
    gold: list[str]
    named: list[str]
    hit: int
    unsupported: list[str]
    dropped_claims: int
    seconds: float


def gold_sets(gold: dict[str, Any]) -> list[tuple[str, str, str, set[str]]]:
    return [(f, v, q, {cid for cid, c in gold.items() if c["schedule"][f] == v}) for f, v, q in QUESTIONS]


def summarise(rows: list[Scored]) -> dict[str, Any]:
    tp = sum(r.hit for r in rows)
    named = sum(len(r.named) for r in rows)
    gold = sum(len(r.gold) for r in rows)
    return {
        "questions": len(rows),
        "gold_contracts": gold,
        "named_and_supported": named,
        "correct": tp,
        "recall": round(tp / gold, 3) if gold else 0.0,
        "precision": round(tp / named, 3) if named else 0.0,
        "unsupported_dropped": sum(len(r.unsupported) for r in rows),
        "dropped_claims": sum(r.dropped_claims for r in rows),
        "median_seconds": round(sorted(r.seconds for r in rows)[len(rows) // 2], 1) if rows else 0.0,
    }


def run(version: str, gold: dict[str, Any], out_dir: Path, model: str) -> dict[str, Any]:
    from diligence_desk.config import get_settings
    from diligence_desk.db import get_engine
    from diligence_desk.embed import make_embedder
    from diligence_desk.flows import make_model
    from diligence_desk.qa import answer_question, make_agent, schedule_passages
    from diligence_desk.report import load
    from diligence_desk.search import search

    engine, embedder = get_engine(), make_embedder(get_settings())
    agent = make_agent(make_model(model))
    report = load(engine)
    schedule = schedule_passages(list(report.approved)) if version == "v2" else None
    rows: list[Scored] = []
    for f, v, q, want in gold_sets(gold):
        t0 = time.monotonic()
        res = answer_question(agent, q, search(engine, embedder, q, limit=5), schedule)
        rows.append(
            Scored(f, v, q, sorted(want), res.contracts, len(set(res.contracts) & want),
                   res.unsupported_contracts, len(res.dropped), round(time.monotonic() - t0, 1))
        )  # fmt: skip
        print(f"{version} {f}={v}: gold {len(want)}, named {len(res.contracts)}, correct {rows[-1].hit}")
    summary = {"version": version, "model": model, "run": report.run_id, **summarise(rows)}
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / f"qa_eval_{version}.json").write_text(
        json.dumps({"summary": summary, "questions": [asdict(r) for r in rows]}, indent=2), encoding="utf-8"
    )
    return summary
