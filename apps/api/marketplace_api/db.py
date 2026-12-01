"""Database access. The API connects as the non-owner app_user role, so Row Level Security
policies always apply. Every data request runs in one transaction that first sets the caller
scope through transaction-local settings (equivalent to SET LOCAL)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)


class Database:
    def __init__(self, url: str, pool_size: int = 10) -> None:
        self.engine: AsyncEngine = create_async_engine(
            url, pool_size=pool_size, max_overflow=5, pool_pre_ping=True
        )
        self.sessionmaker = async_sessionmaker(self.engine, expire_on_commit=False)

    async def dispose(self) -> None:
        await self.engine.dispose()

    @asynccontextmanager
    async def scoped(self, role: str, seller_id: str | None) -> AsyncIterator[AsyncSession]:
        """One transaction with the caller scope applied. Commits on success."""
        async with self.sessionmaker() as session, session.begin():
            await apply_scope(session, role, seller_id)
            yield session


async def apply_scope(session: AsyncSession, role: str, seller_id: str | None) -> None:
    """Equivalent to SET LOCAL app.role and SET LOCAL app.seller_id, with bound values."""
    await session.execute(
        text(
            "SELECT set_config('app.role', :role, true), set_config('app.seller_id', :seller, true)"
        ),
        {"role": role, "seller": seller_id or ""},
    )
