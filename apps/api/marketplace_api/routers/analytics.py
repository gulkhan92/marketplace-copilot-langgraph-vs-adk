"""Analytics endpoints. Every query runs under Row Level Security with the caller scope."""

from __future__ import annotations

import math
from datetime import date
from typing import Annotated, Any, Literal

import anyio
from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from ..analytics import service
from ..analytics.cache import ResponseCache
from ..analytics.context import AnalyticsContext, make_context_dependency
from ..analytics.engine import fetch, month_end
from ..analytics.filters import FilterBuilder
from ..analytics.forecast import ForecastError, forecast_monthly
from ..analytics.models import (
    BreakdownResponse,
    BreakdownRow,
    CohortResponse,
    CohortRow,
    DeliveryDistribution,
    DeliveryInsights,
    DeliverySummary,
    DistributionBin,
    ForecastPoint,
    ForecastResponse,
    FunnelResponse,
    FunnelStage,
    GapBin,
    HeatmapResponse,
    ImpactBucket,
    KpiResponse,
    MetricInfo,
    NewRepeatPoint,
    NewRepeatResponse,
    OrdersPerCustomerBin,
    OrdersPerCustomerResponse,
    ParetoPoint,
    ParetoResponse,
    SellerRow,
    SeriesPoint,
    SparkPoint,
    StateSpread,
    TimeseriesResponse,
    TopSellersResponse,
)
from ..analytics.periods import DateRange, comparison_range, fill_periods, moving_average
from ..errors import ProblemError, problem_responses
from ..security.permissions import Permission

router = APIRouter(prefix="/analytics", tags=["analytics"])
Ctx = Annotated[AnalyticsContext, Depends(make_context_dependency(Permission.ANALYTICS_READ))]
COMMON = problem_responses(401, 403, 422)

TimeseriesMetric = Literal[
    "gmv",
    "net_revenue",
    "freight_revenue",
    "total_payment_value",
    "orders",
    "avg_order_value",
    "estimated_commission_revenue",
]
Grain = Literal["day", "week", "month"]
WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
DEFAULT_MA_WINDOW = {"day": 7, "week": 4, "month": 3}
SHARE_METRICS = {"gmv", "net_revenue", "orders", "total_payment_value", "freight_revenue"}


def get_cache_dep(request: Request) -> ResponseCache:
    cache: ResponseCache = request.app.state.response_cache
    return cache


async def resolve_window(ctx: AnalyticsContext, session: AsyncSession) -> DateRange:
    return await ctx.window(session) or DateRange(date.today(), date.today())


def commission_parameters(rate: float | None) -> dict[str, float]:
    return {"commission_rate": rate} if rate is not None else {}


@router.get(
    "/kpis", response_model=KpiResponse, summary="Key performance indicators", responses=COMMON
)
async def kpis(
    ctx: Ctx,
    grain: Annotated[
        Grain | None, Query(description="Sparkline grain, chosen from the range")
    ] = None,
    include_assumptions: Annotated[
        bool, Query(description="Add the estimated commission revenue (an assumption)")
    ] = False,
    commission_rate: Annotated[float | None, Query(ge=0, le=1)] = None,
) -> Response:
    """Value, change against the previous period and the previous year, and a sparkline for
    each headline metric. Metrics that cannot be computed under the chosen filters are returned
    with `available: false` and the reason."""
    metrics = [
        *service.KPI_METRICS,
        *(["estimated_commission_revenue"] if include_assumptions else []),
    ]

    async def compute(session: AsyncSession) -> KpiResponse:
        window = await resolve_window(ctx, session)
        used = service.default_grain(window, grain)
        items = await service.build_kpis(
            ctx, session, metrics, window, used, commission_parameters(commission_rate)
        )
        return KpiResponse(period=service.period_model(window), grain=used, kpis=items)

    return await ctx.respond(
        "kpis", {"grain": grain, "assume": include_assumptions, "rate": commission_rate}, compute
    )


@router.get(
    "/revenue/timeseries",
    response_model=TimeseriesResponse,
    summary="Metric over time",
    responses=COMMON,
)
async def revenue_timeseries(
    ctx: Ctx,
    metric: TimeseriesMetric = "gmv",
    grain: Grain = "month",
    ma_window: Annotated[
        int | None, Query(ge=1, le=60, description="Moving average periods")
    ] = None,
    commission_rate: Annotated[float | None, Query(ge=0, le=1)] = None,
) -> Response:
    """A metric by day, week or month with a trailing moving average and an optional
    comparison series (`compare=previous_period` or `compare=previous_year`) aligned by
    position, so a year-over-year chart can overlay both lines."""
    window_size = ma_window or DEFAULT_MA_WINDOW[grain]

    async def compute(session: AsyncSession) -> TimeseriesResponse:
        window = await resolve_window(ctx, session)
        params = commission_parameters(commission_rate)
        current = await service.series(ctx, session, metric, ctx.filters, window, grain, params)
        values = [v for _, v in current]
        averages = moving_average(values, window_size)
        other = comparison_range(window, ctx.filters.compare)
        comparison: list[float | None] = [None] * len(current)
        comparison_total = None
        if other is not None:
            previous = await service.series(ctx, session, metric, ctx.filters, other, grain, params)
            prev_values = [v for _, v in previous]
            comparison = [
                prev_values[i] if i < len(prev_values) else None for i in range(len(current))
            ]
            totals, _ = await service.total(ctx, session, [metric], ctx.filters, other, params)
            comparison_total = totals.get(metric)
        totals, _ = await service.total(ctx, session, [metric], ctx.filters, window, params)
        points = [
            SeriesPoint(period=p, value=v, moving_average=averages[i], comparison=comparison[i])
            for i, (p, v) in enumerate(current)
        ]
        return TimeseriesResponse(
            metric=MetricInfo(**ctx.engine.describe(metric)),
            grain=grain,
            period=service.period_model(window),
            compare=ctx.filters.compare,
            moving_average_window=window_size,
            total=totals.get(metric),
            comparison_total=comparison_total,
            points=points,
        )

    return await ctx.respond(
        "timeseries",
        {"metric": metric, "grain": grain, "ma": window_size, "rate": commission_rate},
        compute,
    )


async def breakdown(
    ctx: AnalyticsContext,
    session: AsyncSession,
    dimension: str,
    metric: str,
    extra_metrics: list[str],
    limit: int,
    labels: dict[str, str] | None = None,
) -> BreakdownResponse:
    window = await resolve_window(ctx, session)
    spec = ctx.engine.spec(
        [metric, *extra_metrics], ctx.filters, window, dimensions=[dimension], limit=10_000
    )
    rows, _ = await ctx.engine.run_merged(session, spec)
    rows = [r for r in rows if r.get(dimension) is not None]
    rows.sort(key=lambda r: (r.get(metric) is None, -(r.get(metric) or 0), str(r[dimension])))
    total = sum(r[metric] or 0 for r in rows) if metric in SHARE_METRICS else None
    result = [
        BreakdownRow(
            key=str(r[dimension]).strip(),
            label=(labels or {}).get(str(r[dimension]).strip()),
            value=r.get(metric),
            share=(r[metric] / total) if total and r.get(metric) is not None else None,
            orders=r.get("orders") if metric != "orders" else None,
            extra={m: r.get(m) for m in extra_metrics if m != "orders"},
        )
        for r in rows[:limit]
    ]
    rest = rows[limit:]
    if rest:
        other = sum(r[metric] or 0 for r in rest)
        result.append(
            BreakdownRow(
                key="other",
                label="Other",
                value=other,
                share=(other / total) if total else None,
                orders=sum((r.get("orders") or 0) for r in rest) if metric != "orders" else None,
            )
        )
    return BreakdownResponse(
        metric=MetricInfo(**ctx.engine.describe(metric)),
        dimension=dimension,
        period=service.period_model(window),
        total=total,
        rows=result,
    )


async def state_labels(session: AsyncSession) -> dict[str, str]:
    rows = await fetch(session, "SELECT state_code, state_name FROM core.dim_state")
    return {str(r["state_code"]).strip(): r["state_name"] for r in rows}


@router.get(
    "/revenue/by-category",
    response_model=BreakdownResponse,
    summary="Revenue by product category",
    responses=COMMON,
)
async def by_category(ctx: Ctx, limit: Annotated[int, Query(ge=1, le=100)] = 15) -> Response:
    """GMV and orders by English product category. Categories beyond `limit` are grouped as
    `other`. Products without a category appear as `unknown`."""

    async def compute(session: AsyncSession) -> BreakdownResponse:
        return await breakdown(ctx, session, "category", "gmv", ["orders"], limit)

    return await ctx.respond("by-category", {"limit": limit}, compute)


@router.get(
    "/revenue/by-state",
    response_model=BreakdownResponse,
    summary="Revenue by customer state",
    responses=COMMON,
)
async def by_state(ctx: Ctx) -> Response:
    """GMV, orders and average order value by customer state, for the Brazil map."""

    async def compute(session: AsyncSession) -> BreakdownResponse:
        labels = await state_labels(session)
        return await breakdown(
            ctx, session, "state", "gmv", ["orders", "avg_order_value"], 100, labels
        )

    return await ctx.respond("by-state", {}, compute)


@router.get(
    "/revenue/by-payment",
    response_model=BreakdownResponse,
    summary="Payment mix",
    responses=COMMON,
)
async def by_payment(ctx: Ctx) -> Response:
    """Total payment value, orders and average installments by payment method."""

    async def compute(session: AsyncSession) -> BreakdownResponse:
        return await breakdown(
            ctx, session, "payment_type", "total_payment_value", ["orders", "avg_installments"], 20
        )

    return await ctx.respond("by-payment", {}, compute)


@router.get(
    "/revenue/installments",
    response_model=BreakdownResponse,
    summary="Orders by number of installments",
    responses=COMMON,
)
async def installments(ctx: Ctx) -> Response:
    """Orders and payment value by number of installments, in ascending order."""

    async def compute(session: AsyncSession) -> BreakdownResponse:
        result = await breakdown(
            ctx, session, "installments", "orders", ["total_payment_value"], 100
        )
        result.rows.sort(key=lambda r: int(r.key) if r.key.isdigit() else 10_000)
        return result

    return await ctx.respond("installments", {}, compute)


STAGES: list[tuple[str, set[str] | None]] = [
    ("purchased", None),
    ("approved", {"approved", "invoiced", "processing", "shipped", "delivered"}),
    ("shipped", {"shipped", "delivered"}),
    ("delivered", {"delivered"}),
]


@router.get(
    "/orders/funnel", response_model=FunnelResponse, summary="Order funnel", responses=COMMON
)
async def funnel(ctx: Ctx) -> Response:
    """Orders reaching each stage, derived from the final order status. The source holds only
    the last status, so an order canceled after shipping is counted as canceled."""

    async def compute(session: AsyncSession) -> FunnelResponse:
        window = await resolve_window(ctx, session)
        clauses, params = FilterBuilder(ctx.engine.layer).where(
            "orders", ctx.filters, date_from=window.start, date_to=window.end
        )
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        rows = await fetch(
            session,
            f"SELECT order_status, count(*) AS orders FROM analytics.orders_enriched{where} GROUP BY 1",
            params,
        )
        by_status = {r["order_status"]: int(r["orders"]) for r in rows}
        total = sum(by_status.values())
        stages = []
        for name, statuses in STAGES:
            count = total if statuses is None else sum(by_status.get(s, 0) for s in statuses)
            stages.append(
                FunnelStage(stage=name, orders=count, share=count / total if total else None)
            )
        lost = by_status.get("canceled", 0) + by_status.get("unavailable", 0)
        return FunnelResponse(
            period=service.period_model(window),
            total_orders=total,
            stages=stages,
            by_status=dict(sorted(by_status.items())),
            cancellation_rate=lost / total if total else None,
            note="Stages are derived from the final order status of each order.",
        )

    return await ctx.respond("funnel", {}, compute)


@router.get(
    "/orders/heatmap",
    response_model=HeatmapResponse,
    summary="Orders by weekday and hour",
    responses=COMMON,
)
async def heatmap(ctx: Ctx, metric: Literal["orders", "gmv"] = "orders") -> Response:
    """Valid orders (or GMV) by weekday and hour of purchase, in Brazil local time."""

    async def compute(session: AsyncSession) -> HeatmapResponse:
        window = await resolve_window(ctx, session)
        clauses, params = FilterBuilder(ctx.engine.layer).where(
            "orders", ctx.filters, date_from=window.start, date_to=window.end
        )
        where = "".join(f" AND {c}" for c in clauses)
        rows = await fetch(
            session,
            "SELECT extract(isodow FROM purchase_ts)::int AS weekday, "
            "extract(hour FROM purchase_ts)::int AS hour, count(*) AS orders, "
            "coalesce(sum(gmv), 0) AS gmv FROM analytics.orders_enriched "
            f"WHERE is_valid{where} GROUP BY 1, 2",
            params,
        )
        matrix = [[0.0] * 24 for _ in range(7)]
        for r in rows:
            matrix[r["weekday"] - 1][r["hour"]] = float(r[metric])
        return HeatmapResponse(
            metric=metric,
            period=service.period_model(window),
            weekdays=WEEKDAYS,
            hours=list(range(24)),
            matrix=matrix,
            max=max((max(row) for row in matrix), default=0.0),
        )

    return await ctx.respond("heatmap", {"metric": metric}, compute)


def month_index(value: date) -> int:
    return value.year * 12 + value.month - 1


@router.get(
    "/customers/cohorts",
    response_model=CohortResponse,
    summary="Customer retention cohorts",
    responses=COMMON,
)
async def cohorts(ctx: Ctx, months: Annotated[int, Query(ge=1, le=24)] = 12) -> Response:
    """Monthly acquisition cohorts. Retention in month k is the share of the cohort with a valid
    order k months after its first order. The cohort is the month of the first order among the
    filtered orders, and only cohorts inside the date range are returned. Marketplace repeat
    rates are low, so most retention values are small."""

    async def compute(session: AsyncSession) -> CohortResponse:
        window = await resolve_window(ctx, session)
        clauses, params = FilterBuilder(ctx.engine.layer).where("orders", ctx.filters)
        where = "".join(f" AND {c}" for c in clauses)
        params |= {
            "cohort_from": window.start.replace(day=1),
            "cohort_to": window.end,
            "months": months,
        }
        age = (
            "((extract(year FROM b.purchase_month) - extract(year FROM f.cohort)) * 12 "
            "+ extract(month FROM b.purchase_month) - extract(month FROM f.cohort))::int"
        )
        rows = await fetch(
            session,
            "WITH base AS (SELECT customer_unique_id, purchase_month "
            f"FROM analytics.orders_enriched WHERE is_valid{where}), "
            "f AS (SELECT customer_unique_id, min(purchase_month) AS cohort FROM base GROUP BY 1) "
            f"SELECT f.cohort, {age} AS k, count(DISTINCT b.customer_unique_id) AS customers "
            "FROM base b JOIN f USING (customer_unique_id) "
            f"WHERE f.cohort BETWEEN :cohort_from AND :cohort_to AND {age} <= :months "
            "GROUP BY 1, 2 ORDER BY 1, 2",
            params,
        )
        bounds = await ctx.bounds(session)
        last_index = month_index(bounds.end) if bounds else None
        grid: dict[date, dict[int, int]] = {}
        for r in rows:
            grid.setdefault(r["cohort"], {})[r["k"]] = int(r["customers"])
        result = []
        for cohort in sorted(grid):
            size = grid[cohort].get(0, 0)
            retention: list[float | None] = []
            for k in range(months + 1):
                beyond = last_index is not None and month_index(cohort) + k > last_index
                retention.append(None if beyond or not size else grid[cohort].get(k, 0) / size)
            result.append(CohortRow(cohort=cohort, size=size, retention=retention))
        return CohortResponse(
            months=months,
            cohorts=result,
            note="Retention is the share of the cohort with a valid order in the given month.",
        )

    return await ctx.respond("cohorts", {"months": months}, compute)


@router.get(
    "/customers/new-vs-repeat",
    response_model=NewRepeatResponse,
    summary="New versus repeat customers",
    responses=COMMON,
)
async def new_vs_repeat(ctx: Ctx, grain: Literal["week", "month", "quarter"] = "month") -> Response:
    """Customers whose first order falls in the period, customers returning from earlier
    periods, and the repeat rate. Supports date and state filters."""

    async def compute(session: AsyncSession) -> NewRepeatResponse:
        window = await resolve_window(ctx, session)
        metrics = ["new_customers", "repeat_customers", "unique_customers", "repeat_rate"]
        spec = ctx.engine.spec(metrics, ctx.filters, window, grain=grain, limit=10_000)
        rows, unavailable = await ctx.engine.run_merged(session, spec)
        if unavailable:
            raise ProblemError(
                422,
                "unsupported-filter",
                "Unsupported filter",
                "This view supports only date and state filters.",
            )
        by_period = {r["period"]: r for r in rows}
        points = []
        for p in fill_periods(window, grain):
            r = by_period.get(p, {})
            points.append(
                NewRepeatPoint(
                    period=p,
                    new_customers=r.get("new_customers") or 0,
                    repeat_customers=r.get("repeat_customers") or 0,
                    unique_customers=r.get("unique_customers") or 0,
                    repeat_rate=r.get("repeat_rate"),
                )
            )
        return NewRepeatResponse(grain=grain, period=service.period_model(window), points=points)

    return await ctx.respond("new-vs-repeat", {"grain": grain}, compute)


@router.get(
    "/customers/by-state",
    response_model=BreakdownResponse,
    summary="Customers by state",
    responses=COMMON,
)
async def customers_by_state(ctx: Ctx) -> Response:
    """Unique customers by customer state with the repeat rate, for the customer map."""

    async def compute(session: AsyncSession) -> BreakdownResponse:
        labels = await state_labels(session)
        result = await breakdown(
            ctx, session, "state", "unique_customers", ["repeat_rate", "orders"], 100, labels
        )
        total = sum(r.value or 0 for r in result.rows)
        result.total = total
        for r in result.rows:
            r.share = (r.value / total) if total and r.value is not None else None
        return result

    return await ctx.respond("customers-by-state", {}, compute)


ORDER_BINS = 5


@router.get(
    "/customers/orders-distribution",
    response_model=OrdersPerCustomerResponse,
    summary="Orders per customer",
    responses=COMMON,
)
async def orders_per_customer(ctx: Ctx) -> Response:
    """How many customers placed 1, 2, 3, 4 or 5 or more valid orders inside the range. The low
    share of repeat customers is a property of the public dataset, not an error."""

    async def compute(session: AsyncSession) -> OrdersPerCustomerResponse:
        window = await resolve_window(ctx, session)
        clauses, params = FilterBuilder(ctx.engine.layer).where(
            "orders", ctx.filters, date_from=window.start, date_to=window.end
        )
        where = "".join(f" AND {c}" for c in clauses)
        rows = await fetch(
            session,
            "SELECT least(n, :cap) AS bin, count(*) AS customers FROM ("
            "SELECT customer_unique_id, count(*) AS n FROM analytics.orders_enriched "
            f"WHERE is_valid{where} GROUP BY 1) t GROUP BY 1 ORDER BY 1",
            params | {"cap": ORDER_BINS},
        )
        counts = {int(r["bin"]): int(r["customers"]) for r in rows}
        total = sum(counts.values())
        bins = [
            OrdersPerCustomerBin(
                orders=i,
                open_ended=i == ORDER_BINS,
                customers=counts.get(i, 0),
                share=(counts.get(i, 0) / total) if total else None,
            )
            for i in range(1, ORDER_BINS + 1)
        ]
        repeat = total - counts.get(1, 0)
        return OrdersPerCustomerResponse(
            period=service.period_model(window),
            customers=total,
            repeat_customers=repeat,
            repeat_share=(repeat / total) if total else None,
            bins=bins,
            note="Customers are counted by their valid orders inside the selected range.",
        )

    return await ctx.respond("orders-distribution", {}, compute)


@router.get(
    "/delivery/summary",
    response_model=DeliverySummary,
    summary="Delivery performance",
    responses=COMMON,
)
async def delivery_summary(ctx: Ctx) -> Response:
    """Delivery days, on-time rate, late days and carrier handoff time, with comparisons."""

    async def compute(session: AsyncSession) -> DeliverySummary:
        window = await resolve_window(ctx, session)
        grain = service.default_grain(window, None)
        metrics = ["delivery_days", "on_time_rate", "late_days", "carrier_handoff_days"]
        items = await service.build_kpis(ctx, session, metrics, window, grain)
        return DeliverySummary(period=service.period_model(window), metrics=items)

    return await ctx.respond("delivery-summary", {}, compute)


@router.get(
    "/delivery/distribution",
    response_model=DeliveryDistribution,
    summary="Delivery time distribution",
    responses=COMMON,
)
async def delivery_distribution(
    ctx: Ctx, bin_days: Annotated[int, Query(ge=1, le=7)] = 2
) -> Response:
    """Histogram of delivery days for delivered orders, with mean and percentiles. The last
    bin is open-ended from 60 days."""

    async def compute(session: AsyncSession) -> DeliveryDistribution:
        window = await resolve_window(ctx, session)
        clauses, params = FilterBuilder(ctx.engine.layer).where(
            "orders", ctx.filters, date_from=window.start, date_to=window.end
        )
        where = "".join(f" AND {c}" for c in clauses)
        cap = 60 // bin_days
        stats = (
            await fetch(
                session,
                "SELECT count(*) AS n, avg(delivery_days) AS mean, "
                "percentile_cont(0.5) WITHIN GROUP (ORDER BY delivery_days) AS p50, "
                "percentile_cont(0.9) WITHIN GROUP (ORDER BY delivery_days) AS p90, "
                "percentile_cont(0.95) WITHIN GROUP (ORDER BY delivery_days) AS p95 "
                f"FROM analytics.orders_enriched WHERE delivery_days IS NOT NULL{where}",
                params,
            )
        )[0]
        rows = await fetch(
            session,
            "SELECT least(floor(delivery_days / :bin)::int, :cap) AS bin, count(*) AS orders "
            "FROM analytics.orders_enriched "
            f"WHERE delivery_days IS NOT NULL{where} GROUP BY 1 ORDER BY 1",
            params | {"bin": bin_days, "cap": cap},
        )
        counts = {r["bin"]: int(r["orders"]) for r in rows}
        top = max(counts, default=-1)
        bins = [
            DistributionBin(
                lower=i * bin_days,
                upper=None if i == cap else (i + 1) * bin_days,
                orders=counts.get(i, 0),
            )
            for i in range(top + 1)
        ]
        return DeliveryDistribution(
            period=service.period_model(window),
            bin_days=bin_days,
            orders=int(stats["n"]),
            mean=stats["mean"],
            p50=stats["p50"],
            p90=stats["p90"],
            p95=stats["p95"],
            bins=bins,
        )

    return await ctx.respond("delivery-distribution", {"bin": bin_days}, compute)


GAP_BIN_DAYS = 3
GAP_LIMIT = 30
IMPACT_BUCKETS = [
    ("early_8plus", "8 or more days early", "gap_days <= -8"),
    ("early_1_7", "1 to 7 days early", "gap_days BETWEEN -7 AND -1"),
    ("on_day", "On the estimated day", "gap_days = 0"),
    ("late_1_3", "1 to 3 days late", "gap_days BETWEEN 1 AND 3"),
    ("late_4_7", "4 to 7 days late", "gap_days BETWEEN 4 AND 7"),
    ("late_8plus", "8 or more days late", "gap_days >= 8"),
]
MIN_STATE_ORDERS = 20


@router.get(
    "/delivery/insights",
    response_model=DeliveryInsights,
    summary="Delivery gap, review impact and spread by state",
    responses=COMMON,
)
async def delivery_insights(ctx: Ctx) -> Response:
    """Three views of delivery performance for delivered orders: the histogram of the gap between
    the delivery date and the estimated date, the average review score by size of the gap, and the
    quartiles of delivery time per customer state (states with fewer than 20 orders are left out)."""

    async def compute(session: AsyncSession) -> DeliveryInsights:
        window = await resolve_window(ctx, session)
        labels = await state_labels(session)
        clauses, params = FilterBuilder(ctx.engine.layer).where(
            "orders", ctx.filters, date_from=window.start, date_to=window.end
        )
        where = "".join(f" AND {c}" for c in clauses)
        base = (
            "WITH g AS (SELECT e.*, (f.delivered_customer_ts::date - f.estimated_delivery_ts::date) "
            "AS gap_days FROM analytics.orders_enriched e "
            "JOIN core.fact_orders f ON f.order_id = e.order_id "
            "WHERE e.is_delivered AND f.delivered_customer_ts IS NOT NULL) "
        )
        stats = (
            await fetch(
                session,
                base + "SELECT count(*) AS n, avg(gap_days) AS mean, "
                "percentile_cont(0.5) WITHIN GROUP (ORDER BY gap_days) AS median "
                f"FROM g WHERE true{where}",
                params,
            )
        )[0]
        bin_rows = await fetch(
            session,
            base + "SELECT floor((greatest(least(gap_days, :cap), -:cap)) / :w)::int AS bin, "
            f"count(*) AS orders FROM g WHERE true{where} GROUP BY 1 ORDER BY 1",
            params | {"cap": GAP_LIMIT, "w": GAP_BIN_DAYS},
        )
        counts = {int(r["bin"]): int(r["orders"]) for r in bin_rows}
        low, high = -GAP_LIMIT // GAP_BIN_DAYS, GAP_LIMIT // GAP_BIN_DAYS
        gap_bins = [
            GapBin(
                lower=i * GAP_BIN_DAYS,
                upper=None if i == high else (i + 1) * GAP_BIN_DAYS - 1,
                orders=counts.get(i, 0),
            )
            for i in range(low, high + 1)
        ]
        cases = ", ".join(
            f"count(*) FILTER (WHERE {cond}) AS {key}_n, "
            f"count(review_score) FILTER (WHERE {cond}) AS {key}_r, "
            f"avg(review_score) FILTER (WHERE {cond}) AS {key}_avg, "
            f"avg((review_score <= 2)::int) FILTER (WHERE {cond} AND review_score IS NOT NULL) "
            f"AS {key}_low"
            for key, _, cond in IMPACT_BUCKETS
        )
        impact = (await fetch(session, base + f"SELECT {cases} FROM g WHERE true{where}", params))[
            0
        ]
        review_impact = [
            ImpactBucket(
                key=key,
                label=label,
                orders=int(impact[f"{key}_n"] or 0),
                reviewed_orders=int(impact[f"{key}_r"] or 0),
                avg_review_score=_round(impact[f"{key}_avg"], 2),
                low_score_share=_round(impact[f"{key}_low"], 4),
            )
            for key, label, _ in IMPACT_BUCKETS
        ]
        spread_rows = await fetch(
            session,
            base + "SELECT customer_state AS state, count(*) AS n, "
            "percentile_cont(0.05) WITHIN GROUP (ORDER BY delivery_days) AS p05, "
            "percentile_cont(0.25) WITHIN GROUP (ORDER BY delivery_days) AS q1, "
            "percentile_cont(0.5) WITHIN GROUP (ORDER BY delivery_days) AS median, "
            "percentile_cont(0.75) WITHIN GROUP (ORDER BY delivery_days) AS q3, "
            "percentile_cont(0.95) WITHIN GROUP (ORDER BY delivery_days) AS p95 "
            f"FROM g WHERE delivery_days IS NOT NULL{where} "
            "GROUP BY 1 HAVING count(*) >= :min_orders ORDER BY median DESC, 1",
            params | {"min_orders": MIN_STATE_ORDERS},
        )
        spread = [
            StateSpread(
                state=str(r["state"]).strip(),
                label=labels.get(str(r["state"]).strip()),
                orders=int(r["n"]),
                p05=_round(r["p05"], 1),
                q1=_round(r["q1"], 1),
                median=_round(r["median"], 1),
                q3=_round(r["q3"], 1),
                p95=_round(r["p95"], 1),
            )
            for r in spread_rows
        ]
        return DeliveryInsights(
            period=service.period_model(window),
            orders=int(stats["n"]),
            mean_gap_days=_round(stats["mean"], 2),
            median_gap_days=_round(stats["median"], 1),
            gap_bins=gap_bins,
            review_impact=review_impact,
            state_spread=spread,
            note="The gap is the delivery date minus the estimated date in days (negative means "
            "early). Gaps beyond 30 days are grouped into the end bins. Review impact uses the "
            "orders that have a review.",
        )

    return await ctx.respond("delivery-insights", {}, compute)


def _round(value: Any, digits: int) -> float | None:
    return None if value is None else round(float(value), digits)


@router.get(
    "/delivery/by-state",
    response_model=BreakdownResponse,
    summary="Delivery performance by state",
    responses=COMMON,
)
async def delivery_by_state(ctx: Ctx) -> Response:
    """On-time rate by customer state, with mean delivery days and orders."""

    async def compute(session: AsyncSession) -> BreakdownResponse:
        labels = await state_labels(session)
        result = await breakdown(
            ctx, session, "state", "on_time_rate", ["delivery_days", "orders"], 100, labels
        )
        result.total = None
        return result

    return await ctx.respond("delivery-by-state", {}, compute)


@router.get(
    "/sellers/top", response_model=TopSellersResponse, summary="Top sellers", responses=COMMON
)
async def top_sellers(
    ctx: Ctx,
    limit: Annotated[int, Query(ge=1, le=100)] = 10,
    with_trend: Annotated[bool, Query(description="Add a GMV series per seller")] = False,
) -> Response:
    """Sellers ranked by GMV with orders, on-time rate and average review score. With
    `with_trend` each seller also carries its GMV per period (a sparkline)."""

    async def compute(session: AsyncSession) -> TopSellersResponse:
        window = await resolve_window(ctx, session)
        spec = ctx.engine.spec(
            ["gmv", "orders"],
            ctx.filters,
            window,
            dimensions=["seller_id"],
            order_by="gmv",
            descending=True,
            limit=limit,
        )
        rows = await ctx.engine.run(session, spec)
        grand, _ = await service.total(ctx, session, ["gmv"], ctx.filters, window)
        ids = [r["seller_id"] for r in rows]
        quality: dict[str, dict[str, Any]] = {}
        if ids:
            narrowed = ctx.filters.model_copy(update={"seller_id": ids})
            qspec = ctx.engine.spec(
                ["on_time_rate", "avg_review_score"],
                narrowed,
                window,
                dimensions=["seller_id"],
                limit=len(ids),
            )
            quality = {r["seller_id"]: r for r in await ctx.engine.run(session, qspec)}
        total = grand.get("gmv")
        trends: dict[str, list[float | None]] = {}
        if with_trend and ids:
            grain = service.default_grain(window, None)
            periods = fill_periods(window, grain)
            tspec = ctx.engine.spec(
                ["gmv"],
                ctx.filters.model_copy(update={"seller_id": ids}),
                window,
                dimensions=["seller_id"],
                grain=grain,
                limit=10_000,
            )
            by_seller: dict[str, dict[Any, Any]] = {i: {} for i in ids}
            for r in await ctx.engine.run(session, tspec):
                by_seller.setdefault(r["seller_id"], {})[r["period"]] = r["gmv"]
            trends = {
                sid: [float(values.get(p) or 0.0) for p in periods]
                for sid, values in by_seller.items()
            }
        sellers = [
            SellerRow(
                seller_id=r["seller_id"],
                gmv=r["gmv"],
                orders=r["orders"],
                on_time_rate=quality.get(r["seller_id"], {}).get("on_time_rate"),
                avg_review_score=quality.get(r["seller_id"], {}).get("avg_review_score"),
                share=(r["gmv"] / total) if total and r["gmv"] is not None else None,
                trend=trends.get(r["seller_id"], []),
            )
            for r in rows
        ]
        return TopSellersResponse(
            period=service.period_model(window), total_gmv=total, sellers=sellers
        )

    return await ctx.respond("top-sellers", {"limit": limit, "trend": with_trend}, compute)


@router.get(
    "/sellers/pareto",
    response_model=ParetoResponse,
    summary="Seller revenue concentration",
    responses=COMMON,
)
async def pareto(ctx: Ctx, max_points: Annotated[int, Query(ge=10, le=500)] = 200) -> Response:
    """All-time cumulative revenue share by seller rank. This view ignores the date range."""

    async def compute(session: AsyncSession) -> ParetoResponse:
        if ctx.filters.state or ctx.filters.category:
            raise ProblemError(
                422,
                "unsupported-filter",
                "Unsupported filter",
                "The Pareto view supports only the seller filter.",
            )
        clauses, params = FilterBuilder(ctx.engine.layer).where("seller_pareto", ctx.filters)
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        rows = await fetch(
            session,
            "SELECT seller_rank, seller_rank_pct, cumulative_share, revenue "
            f"FROM analytics.seller_pareto{where} ORDER BY seller_rank",
            params,
        )
        if len(rows) > max_points:
            step = math.ceil(len(rows) / max_points)
            keep = set(range(0, len(rows), step)) | {len(rows) - 1}
            sampled = [r for i, r in enumerate(rows) if i in keep]
        else:
            sampled = rows
        share = None
        if rows:
            cutoff = max(1, math.ceil(0.10 * len(rows)))
            share = float(rows[cutoff - 1]["cumulative_share"])
        return ParetoResponse(
            sellers=len(rows),
            top_10pct_share=share,
            total_revenue=sum(r["revenue"] for r in rows) if rows else None,
            points=[ParetoPoint(**{k: r[k] for k in ParetoPoint.model_fields}) for r in sampled],
            note="All-time ranking over valid orders. It is not date filterable.",
        )

    return await ctx.respond("pareto", {"max_points": max_points}, compute)


@router.get(
    "/forecast",
    response_model=ForecastResponse,
    summary="Monthly forecast",
    responses={**COMMON, **problem_responses(409)},
)
async def forecast(
    ctx: Ctx,
    metric: Literal["gmv", "net_revenue", "orders"] = "gmv",
    horizon: Annotated[int, Query(ge=1, le=12, description="Months ahead")] = 3,
) -> Response:
    """Exponential smoothing (ETS, damped trend, yearly seasonality from 24 months of history)
    with 80 and 95 percent prediction intervals. Uses complete months only. Without a date range
    the dense window of the dataset is used. This is a statistical projection."""

    async def compute(session: AsyncSession) -> ForecastResponse:
        bounds = await ctx.bounds(session)
        window = None
        if ctx.filters.date_from and ctx.filters.date_to:
            window = DateRange(ctx.filters.date_from, ctx.filters.date_to)
        elif ctx.filters.date_from is None and ctx.filters.date_to is None:
            window = await service.dense_range(session)
        if window is None or bounds is None:
            raise ProblemError(
                409,
                "insufficient-history",
                "Not enough history",
                "There is no data to forecast from.",
            )
        history = await service.series(ctx, session, metric, ctx.filters, window, "month")
        periods = [p for p, _ in history]
        values = [v or 0.0 for _, v in history]
        # Keep complete months only: drop a trailing month the data does not fully cover and a
        # leading month the requested range cuts.
        if periods and bounds.end < month_end(periods[-1]) and window.end >= bounds.end:
            periods, values = periods[:-1], values[:-1]
        if periods and window.start > periods[0]:
            periods, values = periods[1:], values[1:]
        try:
            result = await anyio.to_thread.run_sync(forecast_monthly, periods, values, horizon)
        except ForecastError as exc:
            raise ProblemError(
                409, "insufficient-history", "Forecast not possible", str(exc)
            ) from exc
        return ForecastResponse(
            metric=MetricInfo(**ctx.engine.describe(metric)),
            grain="month",
            model=result.model,
            seasonal_periods=result.seasonal_periods,
            history=[SparkPoint(period=p, value=v) for p, v in zip(periods, values, strict=True)],
            forecast=[
                ForecastPoint(
                    period=r.period,
                    value=r.value,
                    lower_80=r.lower_80,
                    upper_80=r.upper_80,
                    lower_95=r.lower_95,
                    upper_95=r.upper_95,
                )
                for r in result.rows
            ],
            history_months=len(periods),
            note="Statistical projection from past monthly values, not a commitment.",
        )

    return await ctx.respond("forecast", {"metric": metric, "horizon": horizon}, compute)
