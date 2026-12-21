"""All configuration comes from the environment (or `.env`). No credentials have defaults."""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Required at the point of use (db.get_engine): no default, so no password lives in code.
    # Use 127.0.0.1, not localhost: on Windows `localhost` tries IPv6 first and can hang for minutes.
    database_url: str | None = None
    db_connect_timeout_s: int = 3

    # Empty means tracing is off; compose points it at Jaeger.
    otel_exporter_otlp_endpoint: str | None = None
    service_name: str = "diligence-desk"

    api_host: str = "0.0.0.0"  # noqa: S104  inside the container; compose publishes on 127.0.0.1 only
    api_port: int = 8080
    qa_model: str = "claude-sonnet-5-5"

    # ollama: nomic-embed-text on the host. hash: word hashes for CI and smoke tests only (no meaning).
    embed_provider: Literal["ollama", "hash"] = "ollama"
    ollama_url: str = "http://127.0.0.1:11434"
    embed_model: str = "nomic-embed-text"
    embed_dim: int = 768

    # Scanned pages are rendered at this many times 72 dpi before OCR (2.0 = 144 dpi).
    ocr_scale: float = Field(default=2.0, ge=1.0, le=4.0)


@lru_cache
def get_settings() -> Settings:
    return Settings()
