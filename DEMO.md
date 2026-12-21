# Demo run-sheet (CompleteFlow, 15:30)

## Before the call (5 min)
1. Docker Desktop running, then `docker compose up -d db prefect jaeger` (the `api` container is not used:
   its image predates migration 0003, and the QA path needs `claude -p` on the host).
2. API on the host: `API_HOST=127.0.0.1 API_PORT=8089 uv run ddesk-api`
3. UI: `cd web && npx vite` and open http://127.0.0.1:5179
4. Prefect UI http://127.0.0.1:4200 shows the 17 Dec ingest and extraction runs.
5. Warm-up: ask one example question, so the first live answer isn't the slow one.

## Flow (about 6 min)
1. **Problem.** A buy-side lawyer gets a data room and must fill a diligence schedule (change of control,
   assignment, caps and so on) and know where every answer came from.
2. **Ingest (Prefect).** Parse PDF/DOCX, OCR 6 scans (RapidOCR), clause chunking, local embeddings into
   pgvector. 43 files, 970 chunks; a rerun skips unchanged files by sha256.
3. **Extraction (PydanticAI).** Typed schedule per contract with quotes. Code checks quotes word for word,
   and code (not the model) computes red flags and routes fields to review. Eval vs the answer key: 266/266
   and 265/266 fields over two runs, 0 red flags auto-cleared. Click a red cell to show why it went to review.
4. **Ask the data room.** Click the change-of-control example. Each claim shows its quote and ✓ verified;
   failed quotes get one repair attempt, then are dropped and never shown.
5. **Review queue (step 6).** Open C31 "Cap as written": the log shows it was edited from £500,000 to
   £4,000,000 (C31-A1 cl. 2.1). The verified quote supports the OLD value: "verified" means the quote is real,
   not that it is current, which is why amendments go to a lawyer. Try "Save edit" with no reason to show the
   refusal. The header shows the hash chain recomputed on load (`uv run ddesk verify-log` does the same).
   The table refuses UPDATE/DELETE by trigger; tests prove the chain catches an edit made with it disabled.
6. **What broke, and what I'd do next** (the screening question):
   - QA v1 cited the human label ("C32 cl. 12"), which isn't unique, so every claim was dropped. That was safe
     but useless. Fixed with unique passage ids.
   - Retrieval eval (174 templated questions, hit@5): vector 0.667, hybrid 0.494. Hybrid lost, so the default
     is vector. Misses are mostly the right contract but the wrong clause.
   - The live answer misses C03/C07: a "which contracts…" question needs the structured schedule, not top-5
     RAG. Next step: a PydanticAI tool that queries the schedule, plus a reranker. Neither is built yet.
   - Extraction: OCR invents accents on scan quotes, so those fields go to review (left in on purpose as the
     next v1 -> v2 fix).

## Say plainly
- Synthetic data room; the contracts were drafted by a separate model run, and the answer key was written first.
- Claude runs through `claude -p` (subscription) wrapped as a PydanticAI `Model`, not the API.
- No auth (reviewer is a typed name), no deploy, no tracing on the QA path yet. Local only, not published.
