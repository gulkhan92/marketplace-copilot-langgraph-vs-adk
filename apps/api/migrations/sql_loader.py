"""Helper to run the SQL files stored next to the migrations."""

from __future__ import annotations

from pathlib import Path

from alembic import op

SQL_DIR = Path(__file__).parent / "sql"


def run_sql(name: str) -> None:
    """Execute a SQL file as one multi-statement script over the raw psycopg connection."""
    raw = op.get_bind().connection.dbapi_connection
    raw.execute((SQL_DIR / name).read_text(encoding="utf-8"))
