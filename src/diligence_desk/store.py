"""Write parsed documents and their chunks. A document is replaced whole, in one transaction, so a
reader never sees half of an old version and half of a new one."""

from __future__ import annotations

from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, text

from diligence_desk.chunk import Chunk
from diligence_desk.parse import ParsedDoc

ROOT = Path(__file__).resolve().parents[2]


def migrate(engine: Engine) -> None:
    # The working folder first (the container copies alembic.ini there), else the source checkout.
    root = Path.cwd() if (Path.cwd() / "alembic.ini").exists() else ROOT
    cfg = Config(str(root / "alembic.ini"))
    cfg.set_main_option("script_location", str(root / "migrations"))
    with engine.begin() as conn:
        cfg.attributes["connection"] = conn
        command.upgrade(cfg, "head")


def vector_literal(v: list[float]) -> str:
    return "[" + ",".join(f"{x:.7g}" for x in v) + "]"


def current_sha(engine: Engine, doc_id: str) -> str | None:
    with engine.connect() as conn:
        return conn.execute(text("select sha256 from documents where id = :id"), {"id": doc_id}).scalar()


def replace_document(engine: Engine, doc: ParsedDoc, chunks: list[Chunk], vectors: list[list[float]]) -> None:
    if not chunks:
        raise ValueError(f"{doc.doc_id}: no chunks to store")
    if len(chunks) != len(vectors):
        raise ValueError(f"{doc.doc_id}: {len(chunks)} chunks but {len(vectors)} vectors")
    scores = [p.ocr_min_score for p in doc.pages if p.ocr_min_score is not None]
    with engine.begin() as conn:
        conn.execute(text("delete from documents where id = :id"), {"id": doc.doc_id})  # chunks cascade
        conn.execute(
            text(
                "insert into documents (id, amends, file_name, sha256, format, title, pages, ocr_pages, "
                "ocr_min_score) values (:id, :amends, :file_name, :sha256, :format, :title, :pages, "
                ":ocr_pages, :ocr_min_score)"
            ),
            {
                "id": doc.doc_id,
                "amends": doc.amends,
                "file_name": doc.file_name,
                "sha256": doc.sha256,
                "format": doc.format,
                "title": doc.title,
                "pages": len(doc.pages),
                "ocr_pages": doc.ocr_pages,
                "ocr_min_score": min(scores) if scores else None,
            },
        )
        conn.execute(
            text(
                "insert into chunks (doc_id, ord, clause_ref, heading, text, page_start, page_end, "
                "embedding) values (:doc_id, :ord, :clause_ref, :heading, :text, :page_start, :page_end, "
                "cast(:embedding as vector))"
            ),
            [
                {"doc_id": doc.doc_id, **c.model_dump(), "embedding": vector_literal(v)}
                for c, v in zip(chunks, vectors, strict=True)
            ],
        )
