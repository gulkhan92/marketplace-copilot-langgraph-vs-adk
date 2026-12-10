"""Metadata for filters and the public statistics used by the marketing site."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from ..analytics import service
from ..analytics.cache import ResponseCache, make_key
from ..analytics.context import AnalyticsContext, make_context_dependency
from ..analytics.engine import fetch
from ..analytics.models import (
    CategoryInfo,
    FilterOptions,
    MetricInfo,
    Period,
    PublicStats,
    StateInfo,
)
from ..config import Settings
from ..db import Database
from ..deps import get_database, get_settings_dep
from ..errors import problem_responses
from ..rate_limit import limiter, public_limit
from ..security.permissions import Permission
from .analytics import get_cache_dep

router = APIRouter(tags=["meta"])
Ctx = Annotated[AnalyticsContext, Depends(make_context_dependency(Permission.ANALYTICS_READ))]
SELLER_LIST_LIMIT = 100


@router.get(
    "/meta/filters",
    response_model=FilterOptions,
    summary="Valid filter values",
    responses=problem_responses(401, 403),
)
async def filter_options(ctx: Ctx) -> Response:
    """States, categories, sellers (own account only for sellers), payment types, order statuses,
    date bounds and the default dashboard range, plus the metric catalogue."""

    async def compute(session: AsyncSession) -> FilterOptions:
        states = await fetch(
            session, "SELECT state_code, state_name, region FROM core.dim_state ORDER BY state_code"
        )
        categories = await fetch(
            session,
            "SELECT p.category_en AS name, count(*) AS items FROM core.fact_order_items i "
            "JOIN core.dim_product p ON p.product_id = i.product_id GROUP BY 1 ORDER BY 2 DESC, 1",
        )
        sellers = await fetch(
            session,
            "SELECT seller_id FROM core.fact_order_items GROUP BY 1 "
            "ORDER BY sum(price) DESC, 1 LIMIT :n",
            {"n": SELLER_LIST_LIMIT},
        )
        payments = await fetch(
            session,
            "SELECT DISTINCT payment_type FROM core.fact_payments ORDER BY 1",
        )
        statuses = await fetch(session, "SELECT DISTINCT status FROM core.fact_orders ORDER BY 1")
        bounds = await ctx.bounds(session)
        dense = await service.dense_range(session)
        layer = ctx.engine.layer
        return FilterOptions(
            states=[
                StateInfo(
                    code=str(r["state_code"]).strip(), name=r["state_name"], region=r["region"]
                )
                for r in states
            ],
            categories=[CategoryInfo(name=r["name"], items=int(r["items"])) for r in categories],
            sellers=[r["seller_id"] for r in sellers],
            payment_types=[r["payment_type"] for r in payments],
            order_statuses=[r["status"] for r in statuses],
            date_bounds=service.period_model(bounds) if bounds else None,
            default_range=service.period_model(dense) if dense else None,
            grains=list(layer.time_grains),
            compare_modes=["none", "previous_period", "previous_year"],
            metrics=[MetricInfo(**ctx.engine.describe(m)) for m in layer.metrics],
            commission_rate_default=layer.parameters["commission_rate"].default,
        )

    return await ctx.respond("filters", {}, compute, ttl=300)


@router.get(
    "/public/stats",
    response_model=PublicStats,
    summary="Aggregate statistics for the marketing site",
    responses=problem_responses(429),
)
@limiter.limit(public_limit)
async def public_stats(
    request: Request,
    db: Database = Depends(get_database),
    cache: ResponseCache = Depends(get_cache_dep),
    settings: Settings = Depends(get_settings_dep),
) -> Response:
    """Unauthenticated and cached. Returns only dataset-wide counts, no revenue or customer
    level data. Rate limited per address."""
    key = make_key("public", "stats", {})
    entry = cache.get(key)
    state = "hit"
    if entry is None:
        state = "miss"
        async with db.scoped("viewer", None) as session:
            row = (
                await fetch(
                    session,
                    "SELECT (SELECT count(*) FROM core.fact_orders) AS orders, "
                    "(SELECT count(DISTINCT customer_unique_id) FROM core.dim_customer) AS customers, "
                    "(SELECT count(*) FROM core.dim_seller) AS sellers, "
                    "(SELECT count(*) FROM core.fact_reviews) AS reviews, "
                    "(SELECT count(*) FROM core.fact_reviews WHERE has_text) AS written, "
                    "(SELECT count(DISTINCT category_en) FROM core.dim_product) AS categories, "
                    "(SELECT count(DISTINCT c.state_code) FROM core.fact_orders o "
                    " JOIN core.dim_customer c ON c.customer_id = o.customer_id) AS states, "
                    "(SELECT min(purchase_date) FROM core.fact_orders) AS first, "
                    "(SELECT max(purchase_date) FROM core.fact_orders) AS last",
                )
            )[0]
        model = PublicStats(
            orders=row["orders"],
            customers=row["customers"],
            sellers=row["sellers"],
            reviews=row["reviews"],
            written_reviews=row["written"],
            product_categories=row["categories"],
            states=row["states"],
            period=Period(date_from=row["first"], date_to=row["last"]) if row["first"] else None,
            source="Olist Brazilian E-Commerce Public Dataset (CC BY-NC-SA 4.0)",
            note="Illustrative scenario built on a public dataset.",
        )
        entry = cache.put(
            key, model.model_dump_json().encode("utf-8"), settings.public_stats_ttl_seconds
        )
    headers = {
        "ETag": entry.etag,
        "Cache-Control": f"public, max-age={settings.public_stats_ttl_seconds}",
        "X-Cache": state,
    }
    if request.headers.get("if-none-match") == entry.etag:
        return Response(status_code=304, headers=headers)
    return Response(entry.body, media_type="application/json", headers=headers)
