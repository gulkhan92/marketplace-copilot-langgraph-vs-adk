"""Postgres persistence of the graph state (schema lg).

The checkpointer needs autocommit=True and row_factory=dict_row on its connections, and the
tables are created once by `setup()`: run `python -m agents_langgraph.checkpoint setup` after the
migrations (make lg-setup). The runtime connects as app_user, which owns the schema's tables
(it has CREATE on schema lg). Thread id equals conversation id."""

from __future__ import annotations

import argparse
import asyncio
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from urllib.parse import quote

from agent_core.config import AgentSettings
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

SCHEMA = "lg"


def checkpoint_dsn(settings: AgentSettings) -> str:
    return (
        f"postgresql://app_user:{quote(settings.app_user_password, safe='')}"
        f"@{settings.postgres_host}:{settings.postgres_port}/{settings.postgres_db}"
    )


def make_pool(settings: AgentSettings, max_size: int = 4) -> AsyncConnectionPool:
    """Connections the checkpointer accepts: autocommit, dict rows, no prepared statements, and
    the lg schema first on the search path so its tables live there."""
    return AsyncConnectionPool(
        checkpoint_dsn(settings),
        min_size=1,
        max_size=max_size,
        open=False,
        kwargs={
            "autocommit": True,
            "row_factory": dict_row,
            "prepare_threshold": 0,
            "options": f"-c search_path={SCHEMA},public",
        },
    )


@asynccontextmanager
async def open_checkpointer(
    settings: AgentSettings | None = None, *, setup: bool = False
) -> AsyncIterator[AsyncPostgresSaver]:
    pool = make_pool(settings or AgentSettings())
    await pool.open()
    try:
        saver = AsyncPostgresSaver(pool)  # type: ignore[arg-type]
        if setup:
            await saver.setup()
        yield saver
    finally:
        await pool.close()


async def setup_schema(settings: AgentSettings | None = None) -> None:
    """Creates or upgrades the checkpoint tables. Idempotent."""
    async with open_checkpointer(settings, setup=True):
        pass


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Checkpoint schema management")
    parser.add_argument("command", choices=["setup"])
    parser.parse_args(argv)
    asyncio.run(setup_schema())
    print(f"checkpoint tables are ready in schema {SCHEMA}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
