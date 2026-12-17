"""Prefect flows. `ingest_room`: parse (OCR where needed), chunk, embed, store every file in the room.

- Parsing is cached on (file path, SHA-256, OCR scale): an unchanged scan is never OCR'd twice.
- Embedding retries with back-off: Ollama on a busy laptop does time out.
- A file already stored with the same SHA-256 is skipped, so re-running is cheap and safe.
- One bad file does not stop the room; it is reported, and the run fails at the end (fail loud).
"""

from __future__ import annotations

import time
from pathlib import Path

from prefect import flow, get_run_logger, task
from prefect.cache_policies import INPUTS
from pydantic import BaseModel, Field

from diligence_desk.chunk import Chunk, chunk_document, embedding_text
from diligence_desk.config import get_settings
from diligence_desk.db import get_engine
from diligence_desk.embed import make_embedder
from diligence_desk.parse import ParsedDoc, doc_ids, parse_file, sha256_file
from diligence_desk.store import current_sha, replace_document

ROOM_SUFFIXES = {".pdf", ".docx"}


class IngestReport(BaseModel):
    ingested: list[str] = Field(default_factory=list)
    skipped: list[str] = Field(default_factory=list)
    failed: dict[str, str] = Field(default_factory=dict)
    chunks: int = 0
    ocr_pages: int = 0
    seconds: float = 0.0


@task(name="parse", cache_policy=INPUTS, persist_result=True)
def parse_task(path: str, sha256: str, ocr_scale: float) -> ParsedDoc:
    del sha256  # part of the cache key only: a changed file must be parsed again
    return parse_file(Path(path), ocr_scale=ocr_scale)


@task(name="embed", retries=3, retry_delay_seconds=[2, 5, 15])
def embed_task(texts: list[str]) -> list[list[float]]:
    return make_embedder(get_settings()).documents(texts)


@task(name="store")
def store_task(doc: ParsedDoc, chunks: list[Chunk], vectors: list[list[float]]) -> int:
    replace_document(get_engine(), doc, chunks, vectors)
    return len(chunks)


@flow(name="ingest-room")
def ingest_room(room: str = "data/room", force: bool = False, fail_on_error: bool = True) -> IngestReport:
    log = get_run_logger()
    settings = get_settings()
    engine = get_engine()
    report = IngestReport()
    t0 = time.perf_counter()
    files = sorted(p for p in Path(room).iterdir() if p.suffix.lower() in ROOM_SUFFIXES)
    if not files:
        raise FileNotFoundError(f"no .pdf or .docx files in {room}")
    for path in files:
        try:
            doc_id, _ = doc_ids(path.name)
            sha = sha256_file(path)
            if not force and current_sha(engine, doc_id) == sha:
                report.skipped.append(doc_id)
                continue
            doc = parse_task(str(path), sha, settings.ocr_scale)
            chunks = chunk_document(doc)
            texts = [embedding_text(doc, c) for c in chunks]
            report.chunks += store_task(doc, chunks, embed_task(texts))
            report.ocr_pages += doc.ocr_pages
            report.ingested.append(doc_id)
            log.info(
                "%s: %d chunks%s", doc_id, len(texts), f", {doc.ocr_pages} OCR pages" if doc.ocr_pages else ""
            )
        except Exception as exc:  # recorded per file, then raised below: nothing is swallowed
            report.failed[path.name] = f"{type(exc).__name__}: {exc}"
            log.error("%s failed: %s", path.name, report.failed[path.name])
    report.seconds = round(time.perf_counter() - t0, 1)
    log.info(
        "ingested %d, skipped %d, failed %d, %d chunks, %d OCR pages, %.1fs",
        len(report.ingested),
        len(report.skipped),
        len(report.failed),
        report.chunks,
        report.ocr_pages,
        report.seconds,
    )
    if report.failed and fail_on_error:
        raise RuntimeError(f"{len(report.failed)} file(s) failed: {', '.join(report.failed)}")
    return report
