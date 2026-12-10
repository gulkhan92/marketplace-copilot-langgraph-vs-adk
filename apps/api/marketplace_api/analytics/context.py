"""Request context for analytics endpoints: scope aware caching and conditional responses."""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import date
from typing import Any

from fastapi import Depends, Request, Response
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from ..config import Settings
from ..db import Database
from ..deps import (
    Principal,
    get_database,
    get_settings_dep,
    require_permission,
)
from ..security.permissions import Permission
from .cache import ResponseCache, make_key
from .engine import MetricEngine, fetch
from .filters import AnalyticsFilters, get_filters
from .periods import DateRange


@dataclass
class AnalyticsContext:
    request: Request
    principal: Principal
    filters: AnalyticsFilters
    settings: Settings
    db: Database
    engine: MetricEngine
    cache: ResponseCache

    async def respond(
        self,
        name: str,
        params: dict[str, Any],
        compute: Callable[[AsyncSession], Awaitable[BaseModel]],
        *,
        ttl: float | None = None,
    ) -> Response:
        """Serve from the cache when possible, otherwise compute inside one scoped transaction.

        The cache key contains the caller scope. The dependency that authorizes the caller has
        already run, so a cached body is only returned to a caller allowed to see it."""
        ttl = self.settings.analytics_cache_ttl_seconds if ttl is None else ttl
        key = make_key(self.principal.scope_key, name, {**self.filters.cache_params(), **params})
        entry = self.cache.get(key)
        state = "hit"
        if entry is None:
            state = "miss"
            async with self.db.scoped(self.principal.role, self.principal.seller_id) as session:
                model = await compute(session)
            entry = self.cache.put(key, model.model_dump_json().encode("utf-8"), ttl)
        headers = {
            "ETag": entry.etag,
            "Cache-Control": "private, no-cache",
            "X-Cache": state,
        }
        if self.request.headers.get("if-none-match") == entry.etag:
            return Response(status_code=304, headers=headers)
        return Response(entry.body, media_type="application/json", headers=headers)

    async def bounds(self, session: AsyncSession) -> DateRange | None:
        """First and last purchase date visible to the caller."""
        rows = await fetch(
            session,
            "SELECT min(purchase_date) AS first, max(purchase_date) AS last FROM core.fact_orders",
        )
        first, last = rows[0]["first"], rows[0]["last"]
        return DateRange(first, last) if first and last else None

    async def window(self, session: AsyncSession) -> DateRange | None:
        """The requested date range, with missing ends taken from the visible data."""
        f = self.filters
        if f.date_from and f.date_to:
            return DateRange(f.date_from, f.date_to)
        bounds = await self.bounds(session)
        if bounds is None:
            return None
        return DateRange(f.date_from or bounds.start, f.date_to or bounds.end)


def get_engine(request: Request) -> MetricEngine:
    engine: MetricEngine = request.app.state.metric_engine
    return engine


def get_cache(request: Request) -> ResponseCache:
    cache: ResponseCache = request.app.state.response_cache
    return cache


def make_context_dependency(permission: Permission) -> Callable[..., AnalyticsContext]:
    async def dependency(
        request: Request,
        principal: Principal = Depends(require_permission(permission)),  # noqa: B008
        filters: AnalyticsFilters = Depends(get_filters),
        settings: Settings = Depends(get_settings_dep),
        db: Database = Depends(get_database),
        engine: MetricEngine = Depends(get_engine),
        cache: ResponseCache = Depends(get_cache),
    ) -> AnalyticsContext:
        return AnalyticsContext(request, principal, filters, settings, db, engine, cache)

    return dependency


def iso(value: date | None) -> str | None:
    return value.isoformat() if value else None


def dumps(value: object) -> str:
    return json.dumps(value, default=str)
