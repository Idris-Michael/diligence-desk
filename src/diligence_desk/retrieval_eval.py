"""Retrieval eval: for each fact the answer key cites, ask the question a lawyer would and check whether a
chunk holding the key's own quote is in the top 5. Questions are templated from the key (they name the
counterparty), so this measures ranking on clean questions, not on vague ones."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from sqlalchemy import Engine, text

from diligence_desk.citations import normalise
from diligence_desk.embed import Embedder
from diligence_desk.search import Mode, search

TEMPLATES = {
    "governing_law": "Which law governs the {doc_type} with {counterparty}?",
    "change_of_control": "What happens on a change of control under the {doc_type} with {counterparty}?",
    "assignment": "Can the target assign the {doc_type} with {counterparty}?",
    "exclusivity": "Is there any exclusivity in the {doc_type} with {counterparty}?",
    "liability_cap": "What is the liability cap in the {doc_type} with {counterparty}?",
    "termination_for_convenience": (
        "Can either side terminate the {doc_type} with {counterparty} without cause?"
    ),
}
MODES: tuple[Mode, ...] = ("vector", "keyword", "hybrid")


@dataclass(frozen=True)
class Question:
    id: str
    field: str
    text: str
    gold_chunks: frozenset[int]


def load_chunks(engine: Engine) -> list[tuple[int, str, str]]:
    with engine.connect() as conn:
        return [
            (r.id, r.doc_id, normalise(r.text))
            for r in conn.execute(text("select id, doc_id, text from chunks"))
        ]


def build_questions(gold: dict[str, Any], chunks: list[tuple[int, str, str]]) -> list[Question]:
    out: list[Question] = []
    for cid, c in sorted(gold.items()):
        for field, tpl in TEMPLATES.items():
            evidence = c.get("evidence", {}).get(field, [])
            gold_chunks = frozenset(
                chunk_id
                for e in evidence
                for chunk_id, doc_id, body in chunks
                if doc_id == e["doc"] and normalise(e["quote"]) in body
            )
            if gold_chunks:
                q = tpl.format(doc_type=c["doc_type"], counterparty=c["counterparty"])
                out.append(Question(f"{cid}:{field}", field, q, gold_chunks))
    return out


def hit_rate(
    engine: Engine,
    embedder: Embedder,
    questions: list[Question],
    mode: Mode,
    k: int = 5,
    contextual: bool = True,
) -> float:
    hits = sum(
        bool(
            {h.chunk_id for h in search(engine, embedder, q.text, limit=k, mode=mode, contextual=contextual)}
            & q.gold_chunks
        )
        for q in questions
    )
    return hits / len(questions) if questions else 0.0


def evaluate(engine: Engine, embedder: Embedder, gold: dict[str, Any], k: int = 5) -> dict[str, object]:
    questions = build_questions(gold, load_chunks(engine))
    return {
        "questions": len(questions),
        "k": k,
        **{
            f"hit@{k}_{m}_{'ctx' if ctx else 'plain'}": round(
                hit_rate(engine, embedder, questions, m, k, ctx), 3
            )
            for ctx in (False, True)
            for m in MODES
        },
    }
