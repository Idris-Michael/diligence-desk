# Diligence Desk

A due-diligence data-room assistant for a fictional buyer's law firm. It ingests a data room of
synthetic contracts, extracts a typed diligence schedule with a source quote for every field, answers
questions across the room with citations that code checks word for word, and sends anything uncertain
to a lawyer's review queue. Lawyer decisions go on an append-only, hash-chained log, and the red-flag
report is built from approved fields only.

Stack: Python 3.12, FastAPI, PydanticAI, Prefect, PostgreSQL + pgvector, React + TypeScript (Vite).

Demo video (110 s): attached to the [v1.0.0 release](https://github.com/Idris-Michael/diligence-desk/releases/tag/v1.0.0).

## Measured results

Every number below comes from the eval files in [`evals/`](evals/README.md). The data room is synthetic:
40 contracts and 3 amendments drafted by a separate model run, scored against an answer key written first.
Model calls run through the Claude CLI (`claude -p`, claude-sonnet-5-5) wrapped as a PydanticAI `Model`.

| What | Result |
|---|---|
| Extraction vs answer key (266 graded fields, two runs) | 266/266 and 265/266 |
| Red flags accepted without a lawyer (release gate: 0) | 0 in both runs |
| Quotes found word for word in the cited document | 244/244 and 251/251 |
| Retrieval hit@5 (174 templated questions), vector / hybrid | 0.667 / 0.494 |
| Cross-contract questions, recall v1 → v2 (12 questions, 98 gold matches) | 0.224 → 0.735 |
| Cross-contract questions, precision v1 → v2 | 0.917 → 1.0 |

What broke along the way, and the fixes, are written up in [`evals/README.md`](evals/README.md):
a grader that was stricter than the key, PydanticAI retries sent without the error, QA claims all dropped
because the model cited a label that was not unique, hybrid search losing to vector search, and
cross-contract answers that missed contracts outside the top 5 passages.

## How it works

1. **Ingest (Prefect).** Parse PDF and DOCX, OCR the scans (RapidOCR), chunk by clause, embed with
   Ollama `nomic-embed-text`, store in pgvector. A rerun skips unchanged files by SHA-256.
2. **Extract (PydanticAI).** Seven typed fields per contract, each with a quote and a confidence. Code,
   not the model, checks each quote word for word, computes red flags and routes fields to review.
3. **Ask.** Retrieval in code (pgvector, HNSW), then a QA agent whose claims each cite a passage id and a
   quote. An output validator gives one repair attempt; claims that still fail are dropped. qa-v2 also
   passes the lawyer-approved schedule rows, so "which contracts…" questions can see every contract.
4. **Review.** Accept, edit or reject each field. Rules are pure code: an edit needs a reason, a stale
   view is refused, accepting an unverified value needs a note. Decisions are appended to a table that a
   trigger keeps append-only, with a SHA-256 hash chain checked on load and by `ddesk verify-log`.
5. **Export.** XLSX and DOCX red-flag report from approved fields only, with a provenance sheet.
   Export refuses if the review log's chain is broken.

## Run it

```bash
cp .env.example .env            # then set POSTGRES_PASSWORD
docker compose up -d --wait     # Postgres (pgvector), Prefect UI :4200, API :8088, Jaeger :16686
uv sync && uv run pytest        # needs Docker for the pgvector integration tests

ollama pull nomic-embed-text
uv run ddesk migrate
PREFECT_API_URL=http://127.0.0.1:4200/api uv run ddesk ingest
PREFECT_API_URL=http://127.0.0.1:4200/api uv run ddesk extract
uv run ddesk eval               # exits 1 if any red flag was accepted without review

uv run ddesk ask "Which contracts need consent on a change of control?"
uv run ddesk retrieval-eval
uv run ddesk qa-eval --version v2
uv run ddesk verify-log
uv run ddesk export --out reports   # XLSX + DOCX

API_PORT=8089 uv run ddesk-api &       # the UI proxies /api to :8089
cd web && npm install && npm run dev -- --port 5179
```

The extract and QA steps need the Claude CLI signed in. The data room and how its answer key was made:
[`data/README.md`](data/README.md). The demo run-sheet: [`DEMO.md`](DEMO.md).

## Not built

No authentication (the reviewer is a typed name), no deployment, no reranker, no tracing on the QA path.
Twelve QA eval questions is a small set, and they are generated from the answer key's own values.

All contracts and companies in this repository are fictional.
Decision support only: a solicitor remains responsible for the advice.

## Licence

MIT. See [LICENSE](LICENSE).
