"""Hybrid retrieval over clause chunks: pgvector cosine plus Postgres full-text, fused by reciprocal
rank. Each ranker is also exposed alone so the retrieval eval can show what fusion adds (or doesn't)."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

from sqlalchemy import Engine, text

from diligence_desk.embed import Embedder
from diligence_desk.store import vector_literal

RRF_K = 60
POOL = 30  # candidates taken from each ranker before fusion
Mode = Literal["vector", "keyword", "hybrid"]

_STOP = frozenset(
    [
        "the",
        "and",
        "for",
        "are",
        "was",
        "were",
        "with",
        "that",
        "this",
        "from",
        "which",
        "what",
        "who",
        "whom",
        "does",
        "did",
        "has",
        "have",
        "not",
        "any",
        "all",
        "can",
        "may",
        "must",
        "shall",
        "into",
        "than",
        "then",
        "there",
        "their",
        "them",
        "they",
        "its",
        "our",
        "your",
        "out",
        "per",
        "under",
        "over",
        "upon",
    ]
)


@dataclass(frozen=True)
class Hit:
    chunk_id: int
    doc_id: str
    clause_ref: str | None
    heading: str
    text: str
    page_start: int | None
    score: float

    @property
    def key(self) -> str:
        """Unique handle the model cites; `label` is for people and repeats when a clause has no number."""
        return f"P{self.chunk_id}"

    @property
    def label(self) -> str:
        ref = f" cl. {self.clause_ref}" if self.clause_ref else ""
        return f"{self.doc_id}{ref}"


def _row(r: object, score: float) -> Hit:
    return Hit(r.id, r.doc_id, r.clause_ref, r.heading, r.text, r.page_start, score)  # type: ignore[attr-defined]


def or_query(question: str) -> str:
    """Question words joined with OR: a question is not a phrase, so AND-ing every word finds nothing."""
    words = [w.lower() for w in re.findall(r"[A-Za-z0-9]{3,}", question)]
    return " | ".join(dict.fromkeys(w for w in words if w not in _STOP))


# Fixed statements, one per mode: no SQL is built at run time, and user text only goes in bind parameters.
# ctx = chunks embedded (or searched) with the document title, which names both parties, in front.
_VECTOR_SQL = {
    True: text(
        "select c.id, c.doc_id, c.clause_ref, c.heading, c.text, c.page_start, "
        "1 - (c.embedding_ctx <=> cast(:v as vector)) as score from chunks c "
        "where c.embedding_ctx is not null order by c.embedding_ctx <=> cast(:v as vector) limit :n"
    ),
    False: text(
        "select c.id, c.doc_id, c.clause_ref, c.heading, c.text, c.page_start, "
        "1 - (c.embedding <=> cast(:v as vector)) as score from chunks c "
        "where c.embedding is not null order by c.embedding <=> cast(:v as vector) limit :n"
    ),
}
# Contextual keyword search ranks title + heading + clause. 970 rows, so no index is needed.
_KEYWORD_SQL = {
    True: text(
        "select c.id, c.doc_id, c.clause_ref, c.heading, c.text, c.page_start, "
        "ts_rank_cd(to_tsvector('english', d.title || ' ' || c.heading || ' ' || c.text), query) "
        "as score from chunks c "
        "join documents d on d.id = c.doc_id, to_tsquery('english', :q) query "
        "where to_tsvector('english', d.title || ' ' || c.heading || ' ' || c.text) @@ query "
        "order by score desc limit :n"
    ),
    False: text(
        "select c.id, c.doc_id, c.clause_ref, c.heading, c.text, c.page_start, "
        "ts_rank_cd(c.tsv, query) as score from chunks c "
        "join documents d on d.id = c.doc_id, to_tsquery('english', :q) query "
        "where c.tsv @@ query order by score desc limit :n"
    ),
}


def vector_search(
    engine: Engine, embedder: Embedder, question: str, limit: int = POOL, contextual: bool = True
) -> list[Hit]:
    with engine.connect() as conn:
        rows = conn.execute(
            _VECTOR_SQL[contextual], {"v": vector_literal(embedder.query(question)), "n": limit}
        ).all()
    return [_row(r, r.score) for r in rows]


def keyword_search(engine: Engine, question: str, limit: int = POOL, contextual: bool = True) -> list[Hit]:
    q = or_query(question)
    if not q:
        return []
    with engine.connect() as conn:
        rows = conn.execute(_KEYWORD_SQL[contextual], {"q": q, "n": limit}).all()
    return [_row(r, r.score) for r in rows]


def fuse(rankings: list[list[Hit]], k: int = RRF_K) -> list[Hit]:
    """Reciprocal rank fusion: a chunk scores 1/(k+rank) in each list it appears in."""
    score: dict[int, float] = {}
    first: dict[int, Hit] = {}
    for ranking in rankings:
        for rank, hit in enumerate(ranking, start=1):
            score[hit.chunk_id] = score.get(hit.chunk_id, 0.0) + 1.0 / (k + rank)
            first.setdefault(hit.chunk_id, hit)
    order = sorted(score, key=lambda i: score[i], reverse=True)
    return [Hit(**{**first[i].__dict__, "score": score[i]}) for i in order]


def search(
    engine: Engine,
    embedder: Embedder,
    question: str,
    limit: int = 5,
    mode: Mode = "vector",
    contextual: bool = True,
) -> list[Hit]:
    if mode == "vector":
        return vector_search(engine, embedder, question, contextual=contextual)[:limit]
    if mode == "keyword":
        return keyword_search(engine, question, contextual=contextual)[:limit]
    return fuse(
        [
            vector_search(engine, embedder, question, contextual=contextual),
            keyword_search(engine, question, contextual=contextual),
        ]
    )[:limit]


def reembed_contextual(engine: Engine, embedder: Embedder, batch: int = 64) -> int:
    """Fill chunks.embedding_ctx: each chunk embedded with its document title in front."""
    with engine.connect() as conn:
        rows = conn.execute(
            text(
                "select c.id, d.title, c.heading, c.text from chunks c "
                "join documents d on d.id = c.doc_id order by c.id"
            )
        ).all()
    for i in range(0, len(rows), batch):
        part = rows[i : i + batch]
        vecs = embedder.documents([f"{r.title}\n{r.heading}\n{r.text}" for r in part])
        with engine.begin() as conn:
            for r, v in zip(part, vecs, strict=True):
                conn.execute(
                    text("update chunks set embedding_ctx = cast(:v as vector) where id = :id"),
                    {"v": vector_literal(v), "id": r.id},
                )
    return len(rows)
