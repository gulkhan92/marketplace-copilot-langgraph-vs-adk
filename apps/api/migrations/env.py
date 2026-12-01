"""Alembic environment. Migrations run as the app_owner role."""

from __future__ import annotations

import os
from pathlib import Path

from alembic import context
from sqlalchemy import create_engine, pool

REPO_ROOT = Path(__file__).resolve().parents[3]


def read_env_file() -> dict[str, str]:
    values: dict[str, str] = {}
    env_file = REPO_ROOT / ".env"
    if env_file.is_file():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            if line and not line.startswith("#") and "=" in line:
                key, _, value = line.partition("=")
                values[key.strip()] = value.strip()
    return values


def database_url() -> str:
    file_values = read_env_file()

    def get(key: str, default: str) -> str:
        return os.environ.get(key, file_values.get(key, default))

    explicit = os.environ.get("OWNER_DATABASE_URL")
    if explicit:
        return explicit
    return (
        f"postgresql+psycopg://app_owner:{get('APP_OWNER_PASSWORD', '')}"
        f"@{get('POSTGRES_HOST', 'localhost')}:{get('POSTGRES_PORT', '5432')}"
        f"/{get('POSTGRES_DB', 'marketplace')}"
    )


def run_migrations_online() -> None:
    engine = create_engine(database_url(), poolclass=pool.NullPool)
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=None)
        with context.begin_transaction():
            context.run_migrations()


run_migrations_online()
