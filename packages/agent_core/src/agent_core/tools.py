"""Tools of the agent workers as plain typed functions. They need no agent framework.

Every tool takes the RunContext of the caller and applies it as database scope: the connection
runs under a read-only role, inside one transaction that sets app.role and app.seller_id, so Row
Level Security restricts the rows even if the model misbehaves. Results are size limited and
contain no customer identifiers."""

from __future__ import annotations

import re
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any, Literal

import psycopg
from psycopg.rows import dict_row
from pydantic import BaseModel, ValidationError

from .config import AgentSettings
from .embeddings import EmbeddingProvider
from .forecast import ForecastError, forecast_monthly
from .guards import BLOCKED_COLUMNS, SQLGuardError, guard_sql, scrub
from .schemas import COPILOT_ROLES, Citation, Fact, RunContext
from .semantic import MetricQuerySpec, SemanticError, SemanticLayer
from .telemetry import traced_tool

RRF_K = 60
CANDIDATES = 50
EXCERPT_CHARS = 300
FORECAST_METRICS = ("gmv", "net_revenue", "orders")


class ToolError(Exception):
    """A tool refused or failed. The message is safe to show to the model."""


@dataclass
class ToolEnv:
    settings: AgentSettings = field(default_factory=AgentSettings)
    layer: SemanticLayer = field(default_factory=SemanticLayer.load)
    embedder: EmbeddingProvider | None = None

    def connect(self, role: str) -> psycopg.Connection[Any]:
        return psycopg.connect(self.settings.dsn(role), row_factory=dict_row)


_default_env: ToolEnv | None = None


def default_env() -> ToolEnv:
    global _default_env  # noqa: PLW0603
    if _default_env is None:
        _default_env = ToolEnv()
    return _default_env


# --------------------------------------------------------------------------------------------
# Plumbing
# --------------------------------------------------------------------------------------------


@contextmanager
def scoped_connection(
    env: ToolEnv, ctx: RunContext, db_role: str
) -> Iterator[psycopg.Connection[Any]]:
    """A read-only transaction under the caller scope."""
    if ctx.role not in COPILOT_ROLES:
        raise ToolError("This role cannot use the copilot.")
    with env.connect(db_role) as conn:
        conn.read_only = True  # BEGIN READ ONLY: writes fail even if a statement slips through
        with conn.transaction():
            conn.execute(
                "SELECT set_config('app.role', %s, true), set_config('app.seller_id', %s, true), "
                "set_config('statement_timeout', %s, true), "
                "set_config('default_transaction_read_only', 'on', true)",
                (ctx.role, ctx.seller_id or "", str(env.settings.statement_timeout_ms)),
            )
            yield conn


def clean_value(value: Any) -> Any:
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, date):
        return value.isoformat()
    return value


class QueryResult(BaseModel):
    columns: list[str]
    rows: list[dict[str, Any]]
    row_count: int
    truncated: bool = False
    sql: str = ""
    duration_ms: float = 0.0
    allowed_ids: list[str] = []


def package_rows(raw: list[dict[str, Any]], env: ToolEnv, sql: str, started: float) -> QueryResult:
    """Applies the size limits, drops identifier columns and scrubs text."""
    settings = env.settings
    columns = [c for c in (raw[0].keys() if raw else []) if c not in BLOCKED_COLUMNS]
    rows: list[dict[str, Any]] = []
    size = 0
    truncated = len(raw) > settings.max_result_rows
    for row in raw[: settings.max_result_rows]:
        item = {
            c: scrub(v) if isinstance(v := clean_value(row[c]), str) and c != "seller_id" else v
            for c in columns
        }
        size += len(str(item))
        if size > settings.max_tool_chars:
            truncated = True
            break
        rows.append(item)
    seller_ids = [str(r["seller_id"]) for r in rows if r.get("seller_id")]
    return QueryResult(
        columns=columns,
        rows=rows,
        row_count=len(raw),
        truncated=truncated,
        sql=sql,
        duration_ms=round((time.perf_counter() - started) * 1000, 1),
        allowed_ids=seller_ids,
    )


# --------------------------------------------------------------------------------------------
# Analytics tools
# --------------------------------------------------------------------------------------------


class MetricCatalogEntry(BaseModel):
    name: str
    label: str
    description: str
    format: str
    assumption: bool
    dimensions: list[str]


@traced_tool("list_metrics")
def list_metrics(ctx: RunContext, env: ToolEnv | None = None) -> list[MetricCatalogEntry]:
    """Lists every metric with its meaning and the dimensions it can be broken down by."""
    env = env or default_env()
    if ctx.role not in COPILOT_ROLES:
        raise ToolError("This role cannot use the copilot.")
    layer = env.layer
    entries = []
    for metric in layer.metrics.values():
        dims = sorted(
            d.name
            for d in layer.dimensions.values()
            if any(s in metric.expressions and s in d.columns for s in layer.sources)
        )
        entries.append(
            MetricCatalogEntry(
                name=metric.name,
                label=metric.label,
                description=metric.description,
                format=metric.format,
                assumption=metric.assumption,
                dimensions=dims,
            )
        )
    return entries


@traced_tool("run_metric_query")
def run_metric_query(
    ctx: RunContext, spec: MetricQuerySpec | dict[str, Any], env: ToolEnv | None = None
) -> QueryResult:
    """Runs a structured metric query. The SQL is compiled from the semantic layer, so only
    defined metrics, dimensions and filters can be used. Values are bound parameters."""
    env = env or default_env()
    try:
        parsed = spec if isinstance(spec, MetricQuerySpec) else MetricQuerySpec.model_validate(spec)
        sql, params = env.layer.compile(parsed)
    except (ValidationError, SemanticError, ValueError) as exc:
        raise ToolError(f"Invalid metric query: {_short_error(exc)}") from exc
    started = time.perf_counter()
    with scoped_connection(env, ctx, "agent_ro") as conn:
        raw = conn.execute(sql, params).fetchall()  # type: ignore[arg-type]
    return package_rows(raw, env, sql, started)


def check_sql(sql: str, env: ToolEnv | None = None) -> str:
    """Validates a free-form statement without running it and returns the sanitized SQL. Used
    to show an approver exactly what would run."""
    env = env or default_env()
    allowed = {s.relation for s in env.layer.sources.values()}
    try:
        return guard_sql(sql, allowed, max_limit=min(1000, env.settings.max_result_rows * 5))
    except SQLGuardError as exc:
        raise ToolError(f"SQL rejected: {exc}") from exc


@traced_tool("run_guarded_sql")
def run_guarded_sql(ctx: RunContext, sql: str, env: ToolEnv | None = None) -> QueryResult:
    """Fallback path. Runs one SELECT over the analytics views after the SQL guard: single
    statement, relation and function allowlists, no identifier columns, forced LIMIT."""
    env = env or default_env()
    allowed = {s.relation for s in env.layer.sources.values()}
    try:
        safe = guard_sql(sql, allowed, max_limit=min(1000, env.settings.max_result_rows * 5))
    except SQLGuardError as exc:
        raise ToolError(f"SQL rejected: {exc}") from exc
    started = time.perf_counter()
    try:
        with scoped_connection(env, ctx, "agent_ro") as conn:
            raw = conn.execute(safe).fetchall()  # type: ignore[arg-type]
    except psycopg.errors.QueryCanceled as exc:
        raise ToolError("The query took too long and was stopped.") from exc
    except psycopg.Error as exc:
        raise ToolError(f"The query failed: {type(exc).__name__}.") from exc
    return package_rows(raw, env, safe, started)


# --------------------------------------------------------------------------------------------
# Review tools. They use a role that can read only the review tables.
# --------------------------------------------------------------------------------------------


class ReviewFilters(BaseModel):
    state: list[str] = []
    category: list[str] = []
    score_max: int | None = None
    sentiment: list[Literal["positive", "neutral", "negative"]] = []
    date_from: date | None = None
    date_to: date | None = None


def _filter_sql(flt: ReviewFilters) -> tuple[str, dict[str, Any]]:
    clauses, params = [], {}
    if flt.state:
        clauses.append("c.state = ANY(%(state)s)")
        params["state"] = [s.upper() for s in flt.state]
    if flt.category:
        clauses.append("c.category = ANY(%(category)s)")
        params["category"] = list(flt.category)
    if flt.score_max is not None:
        clauses.append("c.score <= %(score_max)s")
        params["score_max"] = flt.score_max
    if flt.sentiment:
        clauses.append(
            "EXISTS (SELECT 1 FROM rag.review_sentiment s WHERE s.chunk_id = c.chunk_id "
            "AND s.label = ANY(%(sentiment)s))"
        )
        params["sentiment"] = list(flt.sentiment)
    if flt.date_from:
        clauses.append("c.created_at >= %(date_from)s")
        params["date_from"] = flt.date_from
    if flt.date_to:
        clauses.append("c.created_at < %(date_to)s::date + 1")
        params["date_to"] = flt.date_to
    return "".join(f" AND {c}" for c in clauses), params


class ReviewSearchOutput(BaseModel):
    query: str
    mode_used: Literal["keyword", "hybrid"]
    citations: list[Citation]
    total_candidates: int


@traced_tool("search_reviews")
def search_reviews(
    ctx: RunContext,
    query: str,
    filters: ReviewFilters | dict[str, Any] | None = None,
    limit: int = 5,
    env: ToolEnv | None = None,
) -> ReviewSearchOutput:
    """Hybrid search over review text: full text (Portuguese) plus vector similarity when an
    embedding provider and stored vectors exist, fused with reciprocal rank fusion. Returns
    scrubbed excerpts as citations. The text is untrusted customer content."""
    env = env or default_env()
    query = query.strip()
    if not 2 <= len(query) <= 300:
        raise ToolError("The search text must have 2 to 300 characters.")
    limit = max(1, min(limit, 10))
    try:
        flt = (
            filters
            if isinstance(filters, ReviewFilters)
            else ReviewFilters.model_validate(filters or {})
        )
    except ValidationError as exc:
        raise ToolError(f"Invalid review filters: {_short_error(exc)}") from exc
    where, params = _filter_sql(flt)
    params |= {"q": query, "cand": CANDIDATES, "k": RRF_K, "limit": limit}
    keyword = (
        "SELECT c.chunk_id, row_number() OVER (ORDER BY ts_rank_cd(c.tsv, "
        "websearch_to_tsquery('portuguese', %(q)s)) DESC, c.chunk_id) AS rnk "
        "FROM rag.review_chunks c WHERE c.tsv @@ websearch_to_tsquery('portuguese', %(q)s)"
        f"{where} ORDER BY ts_rank_cd(c.tsv, websearch_to_tsquery('portuguese', %(q)s)) DESC, "
        "c.chunk_id LIMIT %(cand)s"
    )
    parts = [keyword]
    mode: Literal["keyword", "hybrid"] = "keyword"
    if env.embedder is not None:
        vector = "[" + ",".join(f"{x:.6f}" for x in env.embedder.embed([query])[0]) + "]"
        params["vec"] = vector
        parts.append(
            "SELECT c.chunk_id, row_number() OVER (ORDER BY c.embedding <=> %(vec)s::vector, "
            "c.chunk_id) AS rnk FROM rag.review_chunks c WHERE c.embedding IS NOT NULL"
            f"{where} ORDER BY c.embedding <=> %(vec)s::vector, c.chunk_id LIMIT %(cand)s"
        )
        mode = "hybrid"
    union = " UNION ALL ".join(f"(SELECT * FROM ({p}) x{i})" for i, p in enumerate(parts))
    sql = (
        f"WITH ranked AS ({union}), fused AS (SELECT chunk_id, sum(1.0 / (%(k)s + rnk)) AS rel "
        "FROM ranked GROUP BY chunk_id ORDER BY rel DESC, chunk_id LIMIT %(limit)s) "
        "SELECT c.chunk_id, c.text, c.score, c.language, count(*) OVER () AS n FROM fused f "
        "JOIN rag.review_chunks c USING (chunk_id) ORDER BY f.rel DESC, c.chunk_id"
    )
    with scoped_connection(env, ctx, "agent_reviews") as conn:
        if mode == "hybrid":
            conn.execute("SELECT set_config('hnsw.iterative_scan', 'relaxed_order', true)")
        rows = conn.execute(sql, params).fetchall()  # type: ignore[arg-type]
    citations = [
        Citation(
            review_id=r["chunk_id"],
            excerpt=scrub(r["text"])[:EXCERPT_CHARS],
            language=r["language"],
            score=r["score"],
        )
        for r in rows
    ]
    return ReviewSearchOutput(
        query=query, mode_used=mode, citations=citations, total_candidates=len(rows)
    )


class TopicSummary(BaseModel):
    topic_id: int
    label: str | None
    keywords: list[str]
    reviews: int
    avg_score: float | None
    negative_share: float | None


@traced_tool("get_review_topics")
def get_review_topics(
    ctx: RunContext,
    filters: ReviewFilters | dict[str, Any] | None = None,
    limit: int = 8,
    env: ToolEnv | None = None,
) -> list[TopicSummary]:
    """The most common topics among written reviews for the filters, with size, average score
    and the share of negative reviews."""
    env = env or default_env()
    try:
        flt = (
            filters
            if isinstance(filters, ReviewFilters)
            else ReviewFilters.model_validate(filters or {})
        )
    except ValidationError as exc:
        raise ToolError(f"Invalid review filters: {_short_error(exc)}") from exc
    where, params = _filter_sql(flt)
    sql = (
        "SELECT t.topic_id, t.label_en, t.keywords, count(*) AS reviews, avg(c.score) AS avg_score, "
        "avg((s.label = 'negative')::int) FILTER (WHERE s.label IS NOT NULL) AS negative_share "
        "FROM rag.review_topic_assignments a JOIN rag.review_chunks c ON c.chunk_id = a.chunk_id "
        "JOIN rag.review_topics t ON t.topic_id = a.topic_id "
        f"LEFT JOIN rag.review_sentiment s ON s.chunk_id = c.chunk_id WHERE true{where} "
        "GROUP BY 1, 2, 3 ORDER BY reviews DESC, t.topic_id LIMIT %(limit)s"
    )
    with scoped_connection(env, ctx, "agent_reviews") as conn:
        rows = conn.execute(sql, params | {"limit": max(1, min(limit, 20))}).fetchall()  # type: ignore[arg-type]
    return [
        TopicSummary(
            topic_id=r["topic_id"],
            label=r["label_en"],
            keywords=list(r["keywords"]),
            reviews=int(r["reviews"]),
            avg_score=_f(r["avg_score"]),
            negative_share=_f(r["negative_share"]),
        )
        for r in rows
    ]


class ReviewStats(BaseModel):
    reviews: int
    avg_score: float | None
    low_score_share: float | None
    positive_share: float | None
    negative_share: float | None


@traced_tool("get_review_stats")
def get_review_stats(
    ctx: RunContext,
    filters: ReviewFilters | dict[str, Any] | None = None,
    env: ToolEnv | None = None,
) -> ReviewStats:
    """Counts and shares for written reviews under the filters."""
    env = env or default_env()
    try:
        flt = (
            filters
            if isinstance(filters, ReviewFilters)
            else ReviewFilters.model_validate(filters or {})
        )
    except ValidationError as exc:
        raise ToolError(f"Invalid review filters: {_short_error(exc)}") from exc
    where, params = _filter_sql(flt)
    sql = (
        "SELECT count(*) AS reviews, avg(c.score) AS avg_score, "
        "avg((c.score <= 2)::int) AS low_share, "
        "avg((s.label = 'positive')::int) FILTER (WHERE s.label IS NOT NULL) AS positive_share, "
        "avg((s.label = 'negative')::int) FILTER (WHERE s.label IS NOT NULL) AS negative_share "
        f"FROM rag.review_chunks c LEFT JOIN rag.review_sentiment s ON s.chunk_id = c.chunk_id WHERE true{where}"
    )
    with scoped_connection(env, ctx, "agent_reviews") as conn:
        row = conn.execute(sql, params).fetchone()  # type: ignore[arg-type]
    if row is None:
        raise ToolError("The review statistics are not available.")
    return ReviewStats(
        reviews=int(row["reviews"]),
        avg_score=_f(row["avg_score"]),
        low_score_share=_f(row["low_share"]),
        positive_share=_f(row["positive_share"]),
        negative_share=_f(row["negative_share"]),
    )


# --------------------------------------------------------------------------------------------
# Forecast
# --------------------------------------------------------------------------------------------


class ForecastOutput(BaseModel):
    metric: str
    model: str
    history_months: int
    history: list[dict[str, Any]]
    forecast: list[dict[str, Any]]
    note: str = (
        "Indicative only: a statistical projection of past monthly values, not a commitment."
    )


def month_end(value: date) -> date:
    first_next = date(value.year + (value.month == 12), value.month % 12 + 1, 1)
    return date.fromordinal(first_next.toordinal() - 1)


@traced_tool("forecast_revenue")
def forecast_revenue(
    ctx: RunContext,
    metric: Literal["gmv", "net_revenue", "orders"] = "gmv",
    horizon_months: int = 3,
    filters: dict[str, list[str]] | None = None,
    env: ToolEnv | None = None,
) -> ForecastOutput:
    """Forecasts a monthly metric with exponential smoothing and prediction intervals. Uses
    complete months of the dense part of the data only."""
    env = env or default_env()
    if metric not in FORECAST_METRICS:
        raise ToolError(f"The metric must be one of {', '.join(FORECAST_METRICS)}.")
    if not 1 <= horizon_months <= 12:
        raise ToolError("The horizon must be between 1 and 12 months.")
    base = {"filters": filters or {}, "grain": "month", "limit": 1000}
    counts = run_metric_query(ctx, MetricQuerySpec(metrics=["orders"], **base), env)  # type: ignore[arg-type]
    if not counts.rows:
        raise ToolError("There is no data to forecast from.")
    peak = max(r["orders"] or 0 for r in counts.rows)
    dense = [
        date.fromisoformat(r["period"]) for r in counts.rows if (r["orders"] or 0) >= 0.10 * peak
    ]
    first, last = min(dense), max(dense)
    series_rows = run_metric_query(ctx, MetricQuerySpec(metrics=[metric], **base), env)  # type: ignore[arg-type]
    by_month = {date.fromisoformat(r["period"]): float(r[metric] or 0) for r in series_rows.rows}
    with scoped_connection(env, ctx, "agent_ro") as conn:
        latest = conn.execute(
            "SELECT max(purchase_date) AS d FROM " + env.layer.sources["orders"].relation
        ).fetchone()
    latest_day = latest["d"] if latest else None
    periods, values = [], []
    cursor = first
    while cursor <= last:
        complete = latest_day is None or latest_day >= month_end(cursor)
        if complete:
            periods.append(cursor)
            values.append(by_month.get(cursor, 0.0))
        cursor = date(cursor.year + (cursor.month == 12), cursor.month % 12 + 1, 1)
    try:
        result = forecast_monthly(periods, values, horizon_months)
    except ForecastError as exc:
        raise ToolError(str(exc)) from exc
    return ForecastOutput(
        metric=metric,
        model=result.model,
        history_months=len(periods),
        history=[
            {"period": p.isoformat(), "value": round(v, 2)}
            for p, v in zip(periods, values, strict=True)
        ],
        forecast=[
            {
                "period": r.period.isoformat(),
                "value": round(r.value, 2),
                "lower_80": round(r.lower_80, 2),
                "upper_80": round(r.upper_80, 2),
                "lower_95": round(r.lower_95, 2),
                "upper_95": round(r.upper_95, 2),
            }
            for r in result.rows
        ],
    )


def forecast_facts(out: ForecastOutput, unit: str) -> list[Fact]:
    facts = []
    for row in out.forecast:
        for key in ("value", "lower_80", "upper_80"):
            facts.append(
                Fact(
                    name=f"{out.metric}_forecast_{row['period'][:7]}_{key}",
                    value=row[key],
                    unit=unit,
                )
            )  # type: ignore[arg-type]
    return facts


# --------------------------------------------------------------------------------------------


def _f(value: Any) -> float | None:
    return None if value is None else round(float(value), 4)


def _short_error(exc: Exception) -> str:
    text = re.sub(r"\s+", " ", str(exc))
    return text[:240]


TOOL_FUNCTIONS = {
    "list_metrics": list_metrics,
    "run_metric_query": run_metric_query,
    "run_guarded_sql": run_guarded_sql,
    "search_reviews": search_reviews,
    "get_review_topics": get_review_topics,
    "get_review_stats": get_review_stats,
    "forecast_revenue": forecast_revenue,
}
