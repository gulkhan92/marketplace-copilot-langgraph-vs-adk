"""Tool definitions in the OpenAI function-calling format, generated from typed argument models.
Each worker sees at most four tools. Framework adapters reuse these definitions."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from .semantic import MetricQuerySpec
from .tools import ReviewFilters


class ListMetricsArgs(BaseModel):
    """List every metric, its meaning and the dimensions it supports."""


class RunMetricQueryArgs(BaseModel):
    """Run a structured metric query (metrics, dimensions, filters, dates, grain)."""

    spec: MetricQuerySpec


class RunGuardedSqlArgs(BaseModel):
    """Fallback: run one SELECT over the analytics views."""

    sql: str = Field(max_length=4000)


class SearchReviewsArgs(BaseModel):
    """Search written reviews with Portuguese search terms."""

    query: str = Field(min_length=2, max_length=300)
    filters: ReviewFilters = Field(default_factory=ReviewFilters)
    limit: int = Field(default=5, ge=1, le=10)


class GetReviewTopicsArgs(BaseModel):
    """Most common review topics for the filters."""

    filters: ReviewFilters = Field(default_factory=ReviewFilters)
    limit: int = Field(default=8, ge=1, le=20)


class GetReviewStatsArgs(BaseModel):
    """Review counts, average score and sentiment shares for the filters."""

    filters: ReviewFilters = Field(default_factory=ReviewFilters)


class ForecastRevenueArgs(BaseModel):
    """Forecast a monthly metric for the next months, with prediction intervals."""

    metric: Literal["gmv", "net_revenue", "orders"] = "gmv"
    horizon_months: int = Field(default=3, ge=1, le=12)
    filters: dict[str, list[str]] = Field(default_factory=dict)


ARG_MODELS: dict[str, type[BaseModel]] = {
    "list_metrics": ListMetricsArgs,
    "run_metric_query": RunMetricQueryArgs,
    "run_guarded_sql": RunGuardedSqlArgs,
    "search_reviews": SearchReviewsArgs,
    "get_review_topics": GetReviewTopicsArgs,
    "get_review_stats": GetReviewStatsArgs,
    "forecast_revenue": ForecastRevenueArgs,
}
WORKER_TOOLS: dict[str, list[str]] = {
    "analytics": ["list_metrics", "run_metric_query", "run_guarded_sql"],
    "reviews": ["search_reviews", "get_review_topics", "get_review_stats"],
    "forecast": ["forecast_revenue"],
}
MAX_TOOLS_PER_WORKER = 4


def openai_tools(worker: str) -> list[dict[str, Any]]:
    """The function-calling definitions for one worker."""
    tools = []
    for name in WORKER_TOOLS[worker]:
        model = ARG_MODELS[name]
        schema = model.model_json_schema()
        schema.pop("title", None)
        tools.append(
            {
                "type": "function",
                "function": {
                    "name": name,
                    "description": (model.__doc__ or name).strip(),
                    "parameters": schema,
                },
            }
        )
    return tools
