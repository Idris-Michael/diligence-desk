-- Runs once, on the first start of an empty volume.
-- One Postgres for the app (ddesk, with pgvector) and for Prefect's own state (prefect).
CREATE EXTENSION IF NOT EXISTS vector;
CREATE DATABASE prefect OWNER ddesk;
