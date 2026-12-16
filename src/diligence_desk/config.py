"""All configuration comes from the environment (or `.env`). No credentials have defaults."""

from __future__ import annotations

from functools import lru_cache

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


@lru_cache
def get_settings() -> Settings:
    return Settings()
