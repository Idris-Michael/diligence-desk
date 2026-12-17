"""Prefect flows.

`ingest_room`: parse (OCR where needed), chunk, embed, store every file in the room.

- Parsing is cached on (file path, SHA-256, OCR scale): an unchanged scan is never OCR'd twice.
- Embedding retries with back-off: Ollama on a busy laptop does time out.
- A file already stored with the same SHA-256 is skipped, so re-running is cheap and safe.
- One bad file does not stop the room; it is reported, and the run fails at the end (fail loud).

`extract_room`: run the extraction agent on every contract, four at a time, into a new extraction run.
- Each contract is retried once (the CLI can time out) and written as soon as it finishes.
- A failed contract is recorded on the run and fails the flow at the end; the others are kept.
"""

from __future__ import annotations

import time
from pathlib import Path

from prefect import flow, get_run_logger, task
from prefect.cache_policies import INPUTS
from prefect.task_runners import ThreadPoolTaskRunner
from pydantic import BaseModel, Field
from pydantic_ai.models import Model

from diligence_desk.chunk import Chunk, chunk_document, embedding_text
from diligence_desk.config import get_settings
from diligence_desk.db import get_engine
from diligence_desk.embed import make_embedder
from diligence_desk.extract import (
    PROMPT_VERSION,
    ContractResult,
    Status,
    contract_ids,
    extract_contract,
    load_pack,
    make_agent,
)
from diligence_desk.llm import ClaudeCliModel
from diligence_desk.parse import ParsedDoc, doc_ids, parse_file, sha256_file
from diligence_desk.results import finish_run, save_contract, start_run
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


# ── Extraction ────────────────────────────────────────────────────────────────


class ExtractReport(BaseModel):
    run_id: str
    extracted: list[str] = Field(default_factory=list)
    failed: dict[str, str] = Field(default_factory=dict)
    needs_review: int = 0
    fields: int = 0
    seconds: float = 0.0


def make_model(name: str) -> Model:
    """The one place a model is chosen; tests replace it."""
    return ClaudeCliModel(model=name)


@task(name="extract-contract", retries=1, retry_delay_seconds=10)
def extract_task(contract_id: str, model_name: str, run_id: str) -> ContractResult:
    engine = get_engine()
    result = extract_contract(make_agent(make_model(model_name)), load_pack(engine, contract_id))
    save_contract(engine, run_id, result)
    return result


@flow(name="extract-room", task_runner=ThreadPoolTaskRunner(max_workers=4))
def extract_room(
    contracts: list[str] | None = None, model_name: str = "claude-sonnet-5-5", fail_on_error: bool = True
) -> ExtractReport:
    log = get_run_logger()
    engine = get_engine()
    ids = contracts or contract_ids(engine)
    if not ids:
        raise LookupError("no contracts in the database; run `ddesk ingest` first")
    report = ExtractReport(run_id=start_run(engine, model_name, PROMPT_VERSION))
    t0 = time.perf_counter()
    futures = {cid: extract_task.submit(cid, model_name, report.run_id) for cid in ids}
    for cid, fut in futures.items():
        try:
            res = fut.result()
        except Exception as exc:  # recorded per contract, raised below
            report.failed[cid] = f"{type(exc).__name__}: {exc}"
            log.error("%s failed: %s", cid, report.failed[cid])
            continue
        report.extracted.append(cid)
        report.fields += len(res.fields)
        report.needs_review += sum(f.status is Status.NEEDS_REVIEW for f in res.fields)
    finish_run(engine, report.run_id, report.failed)
    report.seconds = round(time.perf_counter() - t0, 1)
    log.info(
        "run %s: %d extracted, %d failed, %d/%d fields to review, %.1fs",
        report.run_id,
        len(report.extracted),
        len(report.failed),
        report.needs_review,
        report.fields,
        report.seconds,
    )
    if report.failed and fail_on_error:
        raise RuntimeError(f"{len(report.failed)} contract(s) failed: {', '.join(report.failed)}")
    return report
