"""CSV exports. Authorized with the data:export permission, scoped by Row Level Security and
recorded in the audit log."""

from __future__ import annotations

import csv
import io
from datetime import date
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query, Request, Response

from ..analytics.context import get_engine
from ..analytics.engine import MetricEngine, fetch
from ..analytics.filters import AnalyticsFilters, get_filters
from ..analytics.reviews import EmbeddingService, ReviewFilters, search_reviews
from ..config import Settings
from ..db import Database
from ..deps import Principal, get_database, get_settings_dep, require_permission
from ..errors import problem_responses
from ..security.permissions import Permission
from ..services import audit
from .reviews import get_embedder

router = APIRouter(prefix="/exports", tags=["exports"])
COMMON = problem_responses(401, 403, 422)
FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")
Grain = Literal["day", "week", "month", "quarter", "year"]
CSV_TYPE = "text/csv; charset=utf-8"


def safe_cell(value: Any) -> Any:
    """Neutralizes spreadsheet formula injection in text taken from the data."""
    if isinstance(value, str) and value.startswith(FORMULA_PREFIXES):
        return "'" + value
    return value


def to_csv(columns: list[str], rows: list[dict[str, Any]]) -> bytes:
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(columns)
    for row in rows:
        writer.writerow([safe_cell(row.get(c)) for c in columns])
    return buffer.getvalue().encode("utf-8")


def attachment(name: str, body: bytes) -> Response:
    return Response(
        body,
        media_type=CSV_TYPE,
        headers={
            "Content-Disposition": f'attachment; filename="{name}-{date.today().isoformat()}.csv"',
            "Cache-Control": "no-store",
        },
    )


@router.get(
    "/metrics.csv",
    summary="Export metrics as CSV",
    response_class=Response,
    responses={
        **COMMON,
        200: {
            "description": "CSV file",
            "content": {
                "text/csv": {"example": "state,gmv,orders\nSP,125000.5,820\nRJ,64000.0,410\n"}
            },
        },
    },
)
async def export_metrics(
    request: Request,
    principal: Annotated[Principal, Depends(require_permission(Permission.DATA_EXPORT))],
    filters: Annotated[AnalyticsFilters, Depends(get_filters)],
    engine: Annotated[MetricEngine, Depends(get_engine)],
    db: Annotated[Database, Depends(get_database)],
    settings: Annotated[Settings, Depends(get_settings_dep)],
    metrics: Annotated[list[str], Query(min_length=1, max_length=12)],
    dimensions: Annotated[list[str] | None, Query(max_length=4)] = None,
    grain: Annotated[Grain | None, Query()] = None,
) -> Response:
    """Any combination of metrics and dimensions the semantic layer supports, with the common
    filters. Combinations that no single source supports return a 422 problem."""
    spec = engine.spec(
        metrics,
        filters,
        None,
        dimensions=dimensions,
        grain=grain,
        limit=settings.export_max_rows,
    )
    async with db.scoped(principal.role, principal.seller_id) as session:
        rows = await engine.run(session, spec)
        columns = (["period"] if grain else []) + list(dimensions or []) + list(metrics)
        await audit.record(
            session,
            settings,
            audit.DATA_EXPORT,
            actor_id=principal.user_id,
            resource="export:metrics",
            detail={
                "metrics": metrics,
                "dimensions": dimensions or [],
                "grain": grain,
                "filters": sorted(filters.semantic_filters()),
                "rows": len(rows),
            },
            ip=request.client.host if request.client else None,
        )
    return attachment("metrics", to_csv(columns, rows))


@router.get(
    "/reviews.csv",
    summary="Export reviews as CSV",
    response_class=Response,
    responses={
        **COMMON,
        200: {
            "description": "CSV file",
            "content": {
                "text/csv": {
                    "example": "id,created_at,score,state,category,sentiment,topic,text\n"
                    "12,2018-03-01T10:00:00,5,SP,health_beauty,positive,praise,Produto excelente\n"
                }
            },
        },
    },
)
async def export_reviews(
    request: Request,
    principal: Annotated[Principal, Depends(require_permission(Permission.DATA_EXPORT))],
    filters: Annotated[AnalyticsFilters, Depends(get_filters)],
    embedder: Annotated[EmbeddingService, Depends(get_embedder)],
    db: Annotated[Database, Depends(get_database)],
    settings: Annotated[Settings, Depends(get_settings_dep)],
    q: Annotated[str | None, Query(min_length=2, max_length=300)] = None,
    score_max: Annotated[int | None, Query(ge=1, le=5)] = None,
    limit: Annotated[int, Query(ge=1, le=1000)] = 200,
) -> Response:
    """Review text with score, state, category, sentiment and topic. With `q` the best keyword
    matches are exported (at most 200), otherwise the most recent reviews."""
    flt = ReviewFilters(filters, score_max=score_max)
    columns = ["id", "created_at", "score", "state", "category", "sentiment", "topic", "text"]
    async with db.scoped(principal.role, principal.seller_id) as session:
        if q:
            outcome = await search_reviews(session, embedder, q, "keyword", flt, 0, min(limit, 50))
            rows = outcome.rows
        else:
            clauses, params = flt.clauses("c")
            where = "".join(f" AND {c}" for c in clauses)
            rows = await fetch(
                session,
                "SELECT c.chunk_id AS id, c.created_at, c.score, c.state, c.category, "
                "s.label AS sentiment, t.label_en AS topic, c.text FROM rag.review_chunks c "
                "LEFT JOIN rag.review_sentiment s ON s.chunk_id = c.chunk_id "
                "LEFT JOIN rag.review_topic_assignments a ON a.chunk_id = c.chunk_id "
                f"LEFT JOIN rag.review_topics t ON t.topic_id = a.topic_id WHERE true{where} "
                "ORDER BY c.created_at DESC NULLS LAST, c.chunk_id LIMIT :limit",
                params | {"limit": limit},
            )
        for row in rows:
            row["state"] = (row.get("state") or "").strip() or None
        await audit.record(
            session,
            settings,
            audit.DATA_EXPORT,
            actor_id=principal.user_id,
            resource="export:reviews",
            detail={
                "query_given": bool(q),
                "rows": len(rows),
                "filters": sorted(filters.semantic_filters()),
            },
            ip=request.client.host if request.client else None,
        )
    return attachment("reviews", to_csv(columns, rows))
