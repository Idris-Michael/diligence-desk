# Diligence Desk

A due-diligence data-room assistant for a fictional buyer's law firm. It ingests a data room of
synthetic contracts, extracts a typed diligence schedule with a source passage for every field,
answers questions across the room with citations that code checks word for word, and sends
anything uncertain to a lawyer's review queue with an audit trail.

**Status: in progress.** Results will be published here only once they are measured.

Stack: Python, FastAPI, PydanticAI, Prefect, PostgreSQL + pgvector, React + TypeScript.

## Run it (so far)

```bash
cp .env.example .env            # then set POSTGRES_PASSWORD
docker compose up -d --wait     # Postgres (pgvector), Prefect UI :4200, API :8088, Jaeger :16686
curl http://127.0.0.1:8088/readyz
uv sync && uv run pytest
```

All contracts and companies in this repository are fictional.
Decision support only: a solicitor remains responsible for the advice.
