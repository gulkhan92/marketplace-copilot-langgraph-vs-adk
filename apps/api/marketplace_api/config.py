"""Application settings read from environment variables (see .env.example)."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import quote

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=REPO_ROOT / ".env", extra="ignore", case_sensitive=False
    )

    app_env: Literal["development", "test", "production"] = "development"
    api_host: str = "127.0.0.1"
    api_port: int = 8080

    postgres_host: str = "localhost"
    postgres_port: int = 5432
    postgres_db: str = "marketplace"
    app_user_password: str = ""
    app_full_password: str = ""
    app_owner_password: str = ""
    db_pool_size: int = 10

    cors_origins: Annotated[list[str], NoDecode] = ["http://localhost:5173"]
    jwt_secret: str = ""
    audit_hash_key: str = ""
    jwt_issuer: str = "marketplace-copilot"
    jwt_audience: str = "marketplace-copilot-web"
    access_token_minutes: int = Field(default=15, ge=1, le=60)
    refresh_token_days: int = Field(default=7, ge=1, le=30)
    cookie_secure: bool = True
    refresh_cookie_name: str = "refresh_token"
    refresh_cookie_path: str = "/api/v1/auth"

    login_rate_limit: str = "10/minute"
    login_free_attempts: int = Field(default=3, ge=1)
    login_backoff_base_seconds: float = Field(default=2.0, gt=0)
    login_backoff_max_seconds: float = Field(default=900.0, gt=0)
    rate_limit_enabled: bool = True

    analytics_cache_ttl_seconds: int = Field(default=60, ge=0)
    analytics_cache_max_entries: int = Field(default=512, ge=1)
    public_stats_ttl_seconds: int = Field(default=300, ge=0)
    public_rate_limit: str = "60/minute"
    contact_rate_limit: str = "5/hour"
    search_embeddings: Literal["auto", "off"] = "auto"
    embedding_model: str = "BAAI/bge-m3"
    embedding_batch_size: int = 32
    export_max_rows: int = Field(default=10_000, ge=1, le=10_000)

    copilot_max_concurrent: int = Field(default=1, ge=1, le=8)
    copilot_queue_size: int = Field(default=8, ge=0, le=100)
    copilot_queue_timeout_seconds: float = Field(default=60.0, gt=0)
    copilot_run_timeout_seconds: float = Field(default=300.0, gt=0)
    copilot_rate_per_minute: int = Field(default=20, ge=1)
    translate_rate_per_minute: int = Field(default=20, ge=1)

    max_request_bytes: int = Field(default=1_048_576, ge=1024)
    trust_forwarded_for: bool = False
    log_level: str = "INFO"

    # Timeouts. Every outbound wait has a bound: the database, the model probe and the pool.
    db_statement_timeout_ms: int = Field(default=30_000, ge=100)
    db_pool_timeout_seconds: float = Field(default=10.0, gt=0)
    db_connect_timeout_seconds: float = Field(default=5.0, gt=0)
    slow_query_ms: int = Field(default=500, ge=1)
    llm_probe_timeout_seconds: float = Field(default=2.0, gt=0)
    llm_probe_ttl_seconds: float = Field(default=10.0, ge=0)

    # Observability. Metrics and trace export are off until configured.
    metrics_enabled: bool = False
    metrics_token: str = ""
    otel_exporter_otlp_endpoint: str = ""
    otel_service_name: str = "marketplace-copilot-api"

    @field_validator("cors_origins", mode="before")
    @classmethod
    def split_origins(cls, value: object) -> object:
        if isinstance(value, str):
            return [item.strip() for item in value.split(",") if item.strip()]
        return value

    @field_validator("cors_origins")
    @classmethod
    def reject_wildcard(cls, value: list[str]) -> list[str]:
        if any(origin == "*" for origin in value):
            raise ValueError("CORS_ORIGINS must list explicit origins, not a wildcard")
        return value

    @model_validator(mode="after")
    def check_secrets(self) -> Settings:
        if len(self.jwt_secret) < 32:
            raise ValueError("JWT_SECRET must contain at least 32 characters")
        if len(self.audit_hash_key) < 32:
            raise ValueError("AUDIT_HASH_KEY must contain at least 32 characters")
        if self.app_env == "production" and not self.cookie_secure:
            raise ValueError("COOKIE_SECURE must be true when APP_ENV=production")
        if self.app_env == "production" and self.metrics_enabled and len(self.metrics_token) < 16:
            raise ValueError("METRICS_TOKEN must contain at least 16 characters in production")
        return self

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"

    @property
    def docs_enabled(self) -> bool:
        return not self.is_production

    def database_url(self, role: str = "app_user") -> str:
        password = self.app_full_password if role == "app_full" else self.app_user_password
        return (
            f"postgresql+asyncpg://{role}:{quote(password, safe='')}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()
