"""Computations shared by several analytics endpoints."""

from __future__ import annotations

from datetime import date
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from .context import AnalyticsContext
from .engine import fetch, month_end
from .filters import AnalyticsFilters
from .models import Comparison, Kpi, MetricInfo, Period, SparkPoint
from .periods import (
    DateRange,
    auto_grain,
    comparison_range,
    delta,
    fill_periods,
    period_start,
)

KPI_METRICS = [
    "gmv",
    "net_revenue",
    "orders",
    "avg_order_value",
    "unique_customers",
    "repeat_rate",
    "on_time_rate",
    "avg_review_score",
]
ADDITIVE_FORMATS = {"currency_brl", "integer"}
DENSE_THRESHOLD = 0.10


def period_model(window: DateRange) -> Period:
    return Period(date_from=window.start, date_to=window.end)


def fill_value(fmt: str, value: Any) -> float | None:
    """Missing periods are zero for additive metrics and unknown for ratios."""
    if value is not None:
        return float(value)
    return 0.0 if fmt in ADDITIVE_FORMATS else None


async def series(
    ctx: AnalyticsContext,
    session: AsyncSession,
    metric: str,
    filters: AnalyticsFilters,
    window: DateRange,
    grain: str,
    parameters: dict[str, float] | None = None,
) -> list[tuple[date, float | None]]:
    """One value per period from the first period start to the last, with gaps filled."""
    spec = ctx.engine.spec(
        [metric], filters, window, grain=grain, parameters=parameters, limit=10_000
    )
    rows = await ctx.engine.run(session, spec)
    by_period = {row["period"]: row[metric] for row in rows}
    fmt = ctx.engine.layer.metrics[metric].format
    return [(p, fill_value(fmt, by_period.get(p))) for p in fill_periods(window, grain)]


async def series_many(
    ctx: AnalyticsContext,
    session: AsyncSession,
    metrics: list[str],
    filters: AnalyticsFilters,
    window: DateRange,
    grain: str,
    parameters: dict[str, float] | None = None,
) -> dict[str, list[tuple[date, float | None]]]:
    """series() for several metrics with as few queries as the sources allow."""
    if not metrics:
        return {}
    spec = ctx.engine.spec(
        metrics, filters, window, grain=grain, parameters=parameters, limit=10_000
    )
    rows, _ = await ctx.engine.run_merged(session, spec)
    by_period = {row["period"]: row for row in rows}
    periods = fill_periods(window, grain)
    result: dict[str, list[tuple[date, float | None]]] = {}
    for metric in metrics:
        fmt = ctx.engine.layer.metrics[metric].format
        result[metric] = [(p, fill_value(fmt, by_period.get(p, {}).get(metric))) for p in periods]
    return result


async def total(
    ctx: AnalyticsContext,
    session: AsyncSession,
    metrics: list[str],
    filters: AnalyticsFilters,
    window: DateRange,
    parameters: dict[str, float] | None = None,
) -> tuple[dict[str, float | None], dict[str, str]]:
    spec = ctx.engine.spec(metrics, filters, window, parameters=parameters)
    rows, unavailable = await ctx.engine.run_merged(session, spec)
    row = rows[0] if rows else {}
    return {m: row.get(m) for m in metrics if m not in unavailable}, unavailable


async def build_kpis(
    ctx: AnalyticsContext,
    session: AsyncSession,
    metrics: list[str],
    window: DateRange,
    grain: str,
    parameters: dict[str, float] | None = None,
) -> list[Kpi]:
    filters = ctx.filters
    current, unavailable = await total(ctx, session, metrics, filters, window, parameters)
    ranges = {mode: comparison_range(window, mode) for mode in ("previous_period", "previous_year")}
    compared: dict[str, tuple[DateRange, dict[str, float | None]]] = {}
    for mode, rng in ranges.items():
        if rng is not None:
            values, _ = await total(ctx, session, metrics, filters, rng, parameters)
            compared[mode] = (rng, values)

    available = [m for m in metrics if m not in unavailable]
    many = await series_many(ctx, session, available, filters, window, grain, parameters)
    sparks = {m: [SparkPoint(period=p, value=v) for p, v in points] for m, points in many.items()}

    kpis: list[Kpi] = []
    for metric in metrics:
        info = MetricInfo(**ctx.engine.describe(metric))
        if metric in unavailable:
            kpis.append(Kpi(metric=info, available=False, reason=unavailable[metric]))
            continue
        value = current.get(metric)
        comparisons: dict[str, Comparison | None] = {"previous_period": None, "previous_year": None}
        for mode, (rng, values) in compared.items():
            previous = values.get(metric)
            change, pct = delta(value, previous)
            comparisons[mode] = Comparison(
                value=previous, delta=change, delta_pct=pct, period=period_model(rng)
            )
        kpis.append(
            Kpi(
                metric=info,
                value=value,
                previous_period=comparisons["previous_period"],
                previous_year=comparisons["previous_year"],
                sparkline=sparks[metric],
            )
        )
    return kpis


async def dense_range(session: AsyncSession) -> DateRange | None:
    """The months with at least 10 percent of the peak monthly order volume, from the first
    to the last of them. Used as the default dashboard window and for forecasting."""
    rows = await fetch(
        session,
        "SELECT date_trunc('month', purchase_date)::date AS month, count(*) AS orders "
        "FROM core.fact_orders WHERE status NOT IN ('canceled', 'unavailable') "
        "GROUP BY 1 ORDER BY 1",
    )
    if not rows:
        return None
    peak = max(r["orders"] for r in rows)
    dense = [r["month"] for r in rows if r["orders"] >= DENSE_THRESHOLD * peak]
    if not dense:
        return None
    edges = (
        await fetch(
            session,
            "SELECT min(purchase_date) AS first, max(purchase_date) AS last FROM core.fact_orders",
        )
    )[0]
    return DateRange(max(dense[0], edges["first"]), min(month_end(dense[-1]), edges["last"]))


def default_grain(window: DateRange, requested: str | None) -> str:
    return requested or auto_grain(window)


def aligned(start: date, grain: str) -> date:
    return period_start(start, grain)
