"""Database access. The API connects as the non-owner app_user role, so Row Level Security
policies always apply. Every data request runs in one transaction that first sets the caller
scope through transaction-local settings (equivalent to SET LOCAL)."""

from __future__ import annotations

import re
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import structlog
from agent_core.telemetry import current_trace_id
from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

log = structlog.get_logger("db")
_WHITESPACE = re.compile(r"\s+")


def _slow_query_log(engine: AsyncEngine, threshold_ms: int) -> None:
    """Logs statements slower than the threshold. Only the start of the statement text is
    written; bound parameters never are."""

    @event.listens_for(engine.sync_engine, "before_cursor_execute")
    def _start(conn, cursor, statement, parameters, context, executemany):  # noqa: ANN001, ANN202
        conn.info.setdefault("query_start", []).append(time.perf_counter())

    @event.listens_for(engine.sync_engine, "after_cursor_execute")
    def _end(conn, cursor, statement, parameters, context, executemany):  # noqa: ANN001, ANN202
        elapsed = (time.perf_counter() - conn.info["query_start"].pop()) * 1000
        if elapsed >= threshold_ms:
            log.warning(
                "slow_query",
                duration_ms=round(elapsed, 1),
                statement=_WHITESPACE.sub(" ", statement)[:160],
            )


class Database:
    def __init__(
        self,
        url: str,
        pool_size: int = 10,
        full_url: str | None = None,
        *,
        statement_timeout_ms: int = 30_000,
        pool_timeout: float = 10.0,
        connect_timeout: float = 5.0,
        slow_query_ms: int = 500,
    ) -> None:
        # Every wait is bounded: connecting, waiting for a pooled connection and running a
        # statement. A stuck query is cancelled by the server, not left to hold a connection.
        options = {
            "pool_size": pool_size,
            "max_overflow": 5,
            "pool_pre_ping": True,
            "pool_timeout": pool_timeout,
            "connect_args": {
                "timeout": connect_timeout,
                "server_settings": {
                    "statement_timeout": str(statement_timeout_ms),
                    "application_name": "marketplace-api",
                },
            },
        }
        self.engine: AsyncEngine = create_async_engine(url, **options)
        _slow_query_log(self.engine, slow_query_ms)
        self.sessionmaker = async_sessionmaker(self.engine, expire_on_commit=False)
        # Connections of the app_full role serve roles that may read every row. Without a
        # configured URL everything uses app_user, which is correct but slower on large scans.
        self.full_engine: AsyncEngine | None = None
        self.full_sessionmaker = self.sessionmaker
        if full_url:
            self.full_engine = create_async_engine(full_url, **options)
            _slow_query_log(self.full_engine, slow_query_ms)
            self.full_sessionmaker = async_sessionmaker(self.full_engine, expire_on_commit=False)

    async def dispose(self) -> None:
        await self.engine.dispose()
        if self.full_engine is not None:
            await self.full_engine.dispose()

    @asynccontextmanager
    async def scoped(self, role: str, seller_id: str | None) -> AsyncIterator[AsyncSession]:
        """One transaction with the caller scope applied. Commits on success.

        Sellers always run as app_user, whose queries the Row Level Security policies restrict.
        Roles that see every row run as app_full, which bypasses the policies."""
        factory = self.sessionmaker if role == "seller" else self.full_sessionmaker
        async with factory() as session, session.begin():
            session.info["unscoped_views"] = role != "seller" and self.full_engine is not None
            await apply_scope(session, role, seller_id)
            yield session


async def apply_scope(session: AsyncSession, role: str, seller_id: str | None) -> None:
    """Equivalent to SET LOCAL app.role and SET LOCAL app.seller_id, with bound values."""
    # The application name carries the trace id, so a statement seen in pg_stat_activity or in
    # the server log leads back to the request that ran it. It reverts at the end of the
    # transaction like the other settings.
    trace_id = current_trace_id()
    await session.execute(
        text(
            "SELECT set_config('app.role', :role, true), set_config('app.seller_id', :seller, true), "
            "set_config('application_name', :app, true)"
        ),
        {
            "role": role,
            "seller": seller_id or "",
            "app": f"marketplace-api trace={trace_id}" if trace_id else "marketplace-api",
        },
    )
