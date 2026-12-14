"""Environment configuration of the agent core (see .env.example)."""

from __future__ import annotations

from pathlib import Path
from urllib.parse import quote

from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[4]


class AgentSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=REPO_ROOT / ".env", extra="ignore", case_sensitive=False
    )

    postgres_host: str = "localhost"
    postgres_port: int = 5432
    postgres_db: str = "marketplace"
    app_user_password: str = ""
    agent_ro_password: str = ""
    agent_reviews_password: str = ""

    llm_base_url: str = "http://localhost:8000/v1"
    llm_model: str = "mlx-community/Qwen3.5-2B-OptiQ-4bit"
    llm_api_key: str = "not-needed"
    llm_timeout_seconds: float = 120.0
    llm_max_retries: int = 2
    llm_seed: int = 7
    llm_thinking: bool = False

    embedding_model: str = "BAAI/bge-m3"
    statement_timeout_ms: int = 5000
    max_result_rows: int = 200
    max_tool_chars: int = 6000

    def dsn(self, role: str) -> str:
        password = {
            "app_user": self.app_user_password,
            "agent_ro": self.agent_ro_password,
            "agent_reviews": self.agent_reviews_password,
        }[role]
        return (
            f"postgresql://{role}:{quote(password, safe='')}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )
