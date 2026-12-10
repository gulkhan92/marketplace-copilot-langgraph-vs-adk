"""Metric engine: runs MetricQuerySpec queries from the semantic layer for the API."""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal
from typing import Any

from agent_core.semantic import MetricQuerySpec, SemanticError, SemanticLayer
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from .filters import AnalyticsFilters
from .periods import DateRange

_PLACEHOLDER = re.compile(r"%\((\w+)\)s")

Row = dict[str, Any]


def to_named(sql: str) -> str:
    """Convert psycopg style placeholders to the named style used by SQLAlchemy text()."""
    return _PLACEHOLDER.sub(r":\1", sql)


def clean(value: Any) -> Any:
    return float(value) if isinstance(value, Decimal) else value


def use_views(session: AsyncSession, sql: str) -> str:
    """Sessions of roles that read every row query the unscoped copy of the views."""
    if session.info.get("unscoped_views"):
        return sql.replace("analytics.", "analytics_full.")
    return sql


async def fetch(session: AsyncSession, sql: str, params: dict[str, Any] | None = None) -> list[Row]:
    result = await session.execute(text(use_views(session, sql)), params or {})
    return [{k: clean(v) for k, v in row.items()} for row in result.mappings().all()]


class MetricEngine:
    def __init__(self, layer: SemanticLayer) -> None:
        self.layer = layer

    def spec(
        self,
        metrics: list[str],
        filters: AnalyticsFilters,
        window: DateRange | None,
        *,
        dimensions: list[str] | None = None,
        grain: str | None = None,
        parameters: dict[str, float] | None = None,
        limit: int = 1000,
        order_by: str | None = None,
        descending: bool = False,
    ) -> MetricQuerySpec:
        return MetricQuerySpec(
            metrics=metrics,
            dimensions=dimensions or [],
            filters=filters.semantic_filters(),
            date_from=window.start if window else filters.date_from,
            date_to=window.end if window else filters.date_to,
            grain=grain,  # type: ignore[arg-type]
            parameters=parameters or {},
            limit=limit,
            order_by=order_by,
            descending=descending,
        )

    async def run(self, session: AsyncSession, spec: MetricQuerySpec) -> list[Row]:
        sql, params = self.layer.compile(spec)
        return await fetch(session, to_named(sql), params)

    def plan(self, spec: MetricQuerySpec) -> tuple[list[list[str]], dict[str, str]]:
        """Group metrics by the source that can serve them together.

        Returns the groups and a map of metrics that no source supports with the requested
        dimensions and filters, with the reason."""
        groups: list[list[str]] = []
        unavailable: dict[str, str] = {}
        for metric in spec.metrics:
            placed = False
            for group in groups:
                try:
                    self.layer.choose_source(spec.model_copy(update={"metrics": [*group, metric]}))
                except SemanticError:
                    continue
                group.append(metric)
                placed = True
                break
            if placed:
                continue
            try:
                self.layer.choose_source(spec.model_copy(update={"metrics": [metric]}))
            except SemanticError as exc:
                unavailable[metric] = str(exc)
            else:
                groups.append([metric])
        return groups, unavailable

    async def run_merged(
        self, session: AsyncSession, spec: MetricQuerySpec
    ) -> tuple[list[Row], dict[str, str]]:
        """Run the metrics of a spec in as few queries as possible and merge the rows by
        period and dimensions. Metrics no source can serve are reported as unavailable."""
        groups, unavailable = self.plan(spec)
        keys = (["period"] if spec.grain else []) + list(spec.dimensions)
        merged: dict[tuple[Any, ...], Row] = {}
        for group in groups:
            rows = await self.run(session, spec.model_copy(update={"metrics": group}))
            for row in rows:
                key = tuple(row[k] for k in keys)
                merged.setdefault(key, {k: row[k] for k in keys}).update(
                    {m: row.get(m) for m in group}
                )
        return list(merged.values()), unavailable

    def describe(self, metric: str) -> dict[str, Any]:
        definition = self.layer.metrics[metric]
        return {
            "name": definition.name,
            "label": definition.label,
            "format": definition.format,
            "description": definition.description,
            "tooltip": definition.tooltip,
            "assumption": definition.assumption,
        }


def month_end(value: date) -> date:
    first_next = date(value.year + (value.month == 12), value.month % 12 + 1, 1)
    return date.fromordinal(first_next.toordinal() - 1)
