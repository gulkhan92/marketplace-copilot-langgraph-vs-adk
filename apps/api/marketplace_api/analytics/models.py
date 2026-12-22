"""Response models. Every top-level response carries an example for the OpenAPI document."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


def example(*values: dict[str, Any]) -> ConfigDict:
    return ConfigDict(json_schema_extra={"examples": list(values)})


class MetricInfo(BaseModel):
    name: str
    label: str
    format: str = Field(description="currency_brl, integer, percent, decimal_1 or decimal_2")
    description: str
    tooltip: str
    assumption: bool = Field(description="True when the value depends on an assumed parameter")


class Period(BaseModel):
    date_from: date
    date_to: date


class Comparison(BaseModel):
    value: float | None
    delta: float | None
    delta_pct: float | None
    period: Period


class SparkPoint(BaseModel):
    period: date
    value: float | None


class Kpi(BaseModel):
    metric: MetricInfo
    available: bool = True
    reason: str | None = None
    value: float | None = None
    previous_period: Comparison | None = None
    previous_year: Comparison | None = None
    sparkline: list[SparkPoint] = []


class KpiResponse(BaseModel):
    model_config = example(
        {
            "period": {"date_from": "2018-01-01", "date_to": "2018-06-30"},
            "grain": "week",
            "kpis": [
                {
                    "metric": {
                        "name": "gmv",
                        "label": "GMV",
                        "format": "currency_brl",
                        "description": "Sum of item prices in valid orders.",
                        "tooltip": "Gross merchandise value",
                        "assumption": False,
                    },
                    "available": True,
                    "value": 7050000.5,
                    "previous_period": {
                        "value": 6100000.0,
                        "delta": 950000.5,
                        "delta_pct": 0.1557,
                        "period": {"date_from": "2017-07-04", "date_to": "2017-12-31"},
                    },
                    "previous_year": None,
                    "sparkline": [{"period": "2018-01-01", "value": 250000.0}],
                }
            ],
        }
    )
    period: Period
    grain: str
    kpis: list[Kpi]


class SeriesPoint(BaseModel):
    period: date
    value: float | None
    moving_average: float | None = None
    comparison: float | None = None


class TimeseriesResponse(BaseModel):
    model_config = example(
        {
            "metric": {
                "name": "gmv",
                "label": "GMV",
                "format": "currency_brl",
                "description": "Sum of item prices in valid orders.",
                "tooltip": "Gross merchandise value",
                "assumption": False,
            },
            "grain": "month",
            "period": {"date_from": "2018-01-01", "date_to": "2018-03-31"},
            "compare": "previous_year",
            "moving_average_window": 3,
            "total": 1200000.0,
            "comparison_total": 800000.0,
            "points": [
                {
                    "period": "2018-01-01",
                    "value": 400000.0,
                    "moving_average": None,
                    "comparison": 250000.0,
                }
            ],
        }
    )
    metric: MetricInfo
    grain: str
    period: Period
    compare: str
    moving_average_window: int
    total: float | None
    comparison_total: float | None
    points: list[SeriesPoint]


class BreakdownRow(BaseModel):
    key: str
    label: str | None = None
    value: float | None
    share: float | None = None
    orders: float | None = None
    extra: dict[str, Any] = {}


class BreakdownResponse(BaseModel):
    model_config = example(
        {
            "metric": {
                "name": "gmv",
                "label": "GMV",
                "format": "currency_brl",
                "description": "Sum of item prices in valid orders.",
                "tooltip": "Gross merchandise value",
                "assumption": False,
            },
            "dimension": "category",
            "period": {"date_from": "2018-01-01", "date_to": "2018-06-30"},
            "total": 1000000.0,
            "rows": [
                {
                    "key": "health_beauty",
                    "label": "health_beauty",
                    "value": 120000.0,
                    "share": 0.12,
                    "orders": 900.0,
                    "extra": {},
                }
            ],
        }
    )
    metric: MetricInfo
    dimension: str
    period: Period
    total: float | None
    rows: list[BreakdownRow]


class FunnelStage(BaseModel):
    stage: str
    orders: int
    share: float | None


class FunnelResponse(BaseModel):
    model_config = example(
        {
            "period": {"date_from": "2018-01-01", "date_to": "2018-06-30"},
            "total_orders": 1000,
            "stages": [
                {"stage": "purchased", "orders": 1000, "share": 1.0},
                {"stage": "delivered", "orders": 940, "share": 0.94},
            ],
            "by_status": {"delivered": 940, "canceled": 10},
            "cancellation_rate": 0.01,
            "note": "Stages are derived from the final order status.",
        }
    )
    period: Period
    total_orders: int
    stages: list[FunnelStage]
    by_status: dict[str, int]
    cancellation_rate: float | None
    note: str


class HeatmapResponse(BaseModel):
    model_config = example(
        {
            "metric": "orders",
            "period": {"date_from": "2018-01-01", "date_to": "2018-06-30"},
            "weekdays": [
                "Monday",
                "Tuesday",
                "Wednesday",
                "Thursday",
                "Friday",
                "Saturday",
                "Sunday",
            ],
            "hours": list(range(24)),
            "matrix": [[0] * 24 for _ in range(7)],
            "max": 0,
        }
    )
    metric: str
    period: Period
    weekdays: list[str]
    hours: list[int]
    matrix: list[list[float]]
    max: float


class CohortRow(BaseModel):
    cohort: date
    size: int
    retention: list[float | None]


class CohortResponse(BaseModel):
    model_config = example(
        {
            "months": 6,
            "cohorts": [
                {
                    "cohort": "2018-01-01",
                    "size": 1200,
                    "retention": [1.0, 0.004, 0.003, None, None, None, None],
                }
            ],
            "note": "Retention is the share of the cohort with a valid order in the month.",
        }
    )
    months: int
    cohorts: list[CohortRow]
    note: str


class NewRepeatPoint(BaseModel):
    period: date
    new_customers: float | None
    repeat_customers: float | None
    unique_customers: float | None
    repeat_rate: float | None


class NewRepeatResponse(BaseModel):
    model_config = example(
        {
            "grain": "month",
            "period": {"date_from": "2018-01-01", "date_to": "2018-03-31"},
            "points": [
                {
                    "period": "2018-01-01",
                    "new_customers": 1100,
                    "repeat_customers": 40,
                    "unique_customers": 1140,
                    "repeat_rate": 0.035,
                }
            ],
        }
    )
    grain: str
    period: Period
    points: list[NewRepeatPoint]


class DeliverySummary(BaseModel):
    model_config = example(
        {
            "period": {"date_from": "2018-01-01", "date_to": "2018-06-30"},
            "metrics": [
                {
                    "metric": {
                        "name": "on_time_rate",
                        "label": "On-time rate",
                        "format": "percent",
                        "description": "Share delivered on time.",
                        "tooltip": "Delivered by the estimated date.",
                        "assumption": False,
                    },
                    "value": 0.93,
                    "previous_period": None,
                    "previous_year": None,
                    "available": True,
                    "reason": None,
                    "sparkline": [],
                }
            ],
        }
    )
    period: Period
    metrics: list[Kpi]


class DistributionBin(BaseModel):
    lower: float
    upper: float | None
    orders: int


class DeliveryDistribution(BaseModel):
    model_config = example(
        {
            "period": {"date_from": "2018-01-01", "date_to": "2018-06-30"},
            "bin_days": 2,
            "orders": 5000,
            "mean": 12.1,
            "p50": 10.2,
            "p90": 22.5,
            "p95": 28.0,
            "bins": [
                {"lower": 0, "upper": 2, "orders": 120},
                {"lower": 60, "upper": None, "orders": 14},
            ],
        }
    )
    period: Period
    bin_days: int
    orders: int
    mean: float | None
    p50: float | None
    p90: float | None
    p95: float | None
    bins: list[DistributionBin]


class SellerRow(BaseModel):
    seller_id: str
    gmv: float | None
    orders: float | None
    on_time_rate: float | None
    avg_review_score: float | None
    share: float | None
    trend: list[float | None] = Field(
        default_factory=list, description="GMV per period over the window, for a sparkline"
    )


class TopSellersResponse(BaseModel):
    model_config = example(
        {
            "period": {"date_from": "2018-01-01", "date_to": "2018-06-30"},
            "total_gmv": 1000000.0,
            "sellers": [
                {
                    "seller_id": "4a3ca9315b744ce9f8e9374361493884",
                    "gmv": 90000.0,
                    "orders": 450.0,
                    "on_time_rate": 0.95,
                    "avg_review_score": 4.2,
                    "share": 0.09,
                }
            ],
        }
    )
    period: Period
    total_gmv: float | None
    sellers: list[SellerRow]


class ParetoPoint(BaseModel):
    seller_rank: int
    seller_rank_pct: float
    cumulative_share: float
    revenue: float


class ParetoResponse(BaseModel):
    model_config = example(
        {
            "sellers": 3000,
            "top_10pct_share": 0.67,
            "total_revenue": 13000000.0,
            "points": [
                {
                    "seller_rank": 1,
                    "seller_rank_pct": 0.0003,
                    "cumulative_share": 0.01,
                    "revenue": 200000.0,
                }
            ],
            "note": "All-time ranking over valid orders. It is not date filterable.",
        }
    )
    sellers: int
    top_10pct_share: float | None
    total_revenue: float | None
    points: list[ParetoPoint]
    note: str


class ForecastPoint(BaseModel):
    period: date
    value: float
    lower_80: float
    upper_80: float
    lower_95: float
    upper_95: float


class ForecastResponse(BaseModel):
    model_config = example(
        {
            "metric": {
                "name": "gmv",
                "label": "GMV",
                "format": "currency_brl",
                "description": "Sum of item prices in valid orders.",
                "tooltip": "Gross merchandise value",
                "assumption": False,
            },
            "grain": "month",
            "model": "ETS(A,Ad,N)",
            "seasonal_periods": None,
            "history": [{"period": "2018-01-01", "value": 400000.0}],
            "forecast": [
                {
                    "period": "2018-09-01",
                    "value": 410000.0,
                    "lower_80": 380000.0,
                    "upper_80": 440000.0,
                    "lower_95": 360000.0,
                    "upper_95": 460000.0,
                }
            ],
            "history_months": 20,
            "note": "Statistical projection, not a commitment.",
        }
    )
    metric: MetricInfo
    grain: str
    model: str
    seasonal_periods: int | None
    history: list[SparkPoint]
    forecast: list[ForecastPoint]
    history_months: int
    note: str


class ReviewHit(BaseModel):
    id: int
    text: str
    highlight: str | None = None
    score: int
    language: str
    state: str | None
    category: str | None
    seller_id: str | None
    created_at: datetime | None
    sentiment: str | None
    topic: str | None
    relevance: float


class ReviewSearchResponse(BaseModel):
    model_config = example(
        {
            "query": "entrega atrasou",
            "mode_requested": "hybrid",
            "mode_used": "keyword",
            "degraded_reason": "Semantic search is not available.",
            "page": 1,
            "page_size": 10,
            "total": 1,
            "has_more": False,
            "results": [
                {
                    "id": 12,
                    "text": "A entrega atrasou muito.",
                    "highlight": "A ⟦entrega⟧ ⟦atrasou⟧ muito.",
                    "score": 1,
                    "language": "pt",
                    "state": "SP",
                    "category": "health_beauty",
                    "seller_id": None,
                    "created_at": "2018-03-01T10:00:00",
                    "sentiment": "negative",
                    "topic": "delivery delay",
                    "relevance": 0.0328,
                }
            ],
        }
    )
    query: str
    mode_requested: str
    mode_used: str
    degraded_reason: str | None
    page: int
    page_size: int
    total: int
    has_more: bool
    results: list[ReviewHit]


class TopicRow(BaseModel):
    topic_id: int
    label: str | None
    keywords: list[str]
    reviews: int
    share: float
    avg_score: float | None
    negative_share: float | None


class TopicsResponse(BaseModel):
    model_config = example(
        {
            "total_reviews": 4000,
            "topics": [
                {
                    "topic_id": 3,
                    "label": "delivery delay",
                    "keywords": ["entrega", "prazo"],
                    "reviews": 600,
                    "share": 0.15,
                    "avg_score": 1.9,
                    "negative_share": 0.82,
                }
            ],
        }
    )
    total_reviews: int
    topics: list[TopicRow]


class SentimentPoint(BaseModel):
    period: date
    reviews: float | None
    avg_score: float | None
    positive_share: float | None
    negative_share: float | None


class SentimentTrendResponse(BaseModel):
    model_config = example(
        {
            "grain": "month",
            "period": {"date_from": "2018-01-01", "date_to": "2018-06-30"},
            "points": [
                {
                    "period": "2018-01-01",
                    "reviews": 900,
                    "avg_score": 4.1,
                    "positive_share": 0.7,
                    "negative_share": 0.15,
                }
            ],
        }
    )
    grain: str
    period: Period
    points: list[SentimentPoint]


class ReviewDetail(BaseModel):
    model_config = example(
        {
            "id": 12,
            "title": None,
            "text": "Produto chegou antes do prazo.",
            "score": 5,
            "language": "pt",
            "state": "SP",
            "category": "health_beauty",
            "seller_id": None,
            "created_at": "2018-03-01T10:00:00",
            "sentiment": "positive",
            "sentiment_score": 0.93,
            "topic": "praise",
        }
    )
    id: int
    title: str | None
    text: str
    score: int
    language: str
    state: str | None
    category: str | None
    seller_id: str | None
    created_at: datetime | None
    sentiment: str | None
    sentiment_score: float | None
    topic: str | None


class PublicStats(BaseModel):
    model_config = example(
        {
            "orders": 99441,
            "customers": 96096,
            "sellers": 3095,
            "reviews": 99224,
            "written_reviews": 40977,
            "product_categories": 73,
            "states": 27,
            "period": {"date_from": "2016-09-04", "date_to": "2018-10-17"},
            "source": "Olist Brazilian E-Commerce Public Dataset (CC BY-NC-SA 4.0)",
            "note": "Illustrative scenario built on a public dataset.",
        }
    )
    orders: int
    customers: int
    sellers: int
    reviews: int
    written_reviews: int
    product_categories: int
    states: int
    period: Period | None
    source: str
    note: str


class StateInfo(BaseModel):
    code: str
    name: str
    region: str


class CategoryInfo(BaseModel):
    name: str
    items: int


class FilterOptions(BaseModel):
    model_config = example(
        {
            "states": [{"code": "SP", "name": "Sao Paulo", "region": "Southeast"}],
            "categories": [{"name": "health_beauty", "items": 9670}],
            "sellers": ["4a3ca9315b744ce9f8e9374361493884"],
            "payment_types": ["credit_card"],
            "order_statuses": ["delivered"],
            "date_bounds": {"date_from": "2016-09-04", "date_to": "2018-10-17"},
            "default_range": {"date_from": "2017-01-01", "date_to": "2018-08-31"},
            "grains": ["day", "week", "month", "quarter", "year"],
            "compare_modes": ["none", "previous_period", "previous_year"],
            "metrics": [],
            "commission_rate_default": 0.1,
        }
    )
    states: list[StateInfo]
    categories: list[CategoryInfo]
    sellers: list[str]
    payment_types: list[str]
    order_statuses: list[str]
    date_bounds: Period | None
    default_range: Period | None
    grains: list[str]
    compare_modes: list[str]
    metrics: list[MetricInfo]
    commission_rate_default: float


class GapBin(BaseModel):
    lower: int
    upper: int | None
    orders: int


class ImpactBucket(BaseModel):
    key: str
    label: str
    orders: int
    reviewed_orders: int
    avg_review_score: float | None
    low_score_share: float | None


class StateSpread(BaseModel):
    state: str
    label: str | None
    orders: int
    p05: float | None
    q1: float | None
    median: float | None
    q3: float | None
    p95: float | None


class DeliveryInsights(BaseModel):
    model_config = example(
        {
            "period": {"date_from": "2018-01-01", "date_to": "2018-06-30"},
            "orders": 5000,
            "mean_gap_days": -11.2,
            "median_gap_days": -12.0,
            "gap_bins": [{"lower": -30, "upper": -27, "orders": 12}],
            "review_impact": [
                {
                    "key": "late_1_3",
                    "label": "1 to 3 days late",
                    "orders": 200,
                    "reviewed_orders": 190,
                    "avg_review_score": 3.1,
                    "low_score_share": 0.42,
                }
            ],
            "state_spread": [
                {
                    "state": "SP",
                    "label": "Sao Paulo",
                    "orders": 2100,
                    "p05": 3.1,
                    "q1": 5.9,
                    "median": 8.2,
                    "q3": 11.7,
                    "p95": 21.0,
                }
            ],
            "note": "The gap is the delivery date minus the estimated date, in days.",
        }
    )
    period: Period
    orders: int
    mean_gap_days: float | None
    median_gap_days: float | None
    gap_bins: list[GapBin]
    review_impact: list[ImpactBucket]
    state_spread: list[StateSpread]
    note: str


class TranslationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    target: str = Field(default="en", pattern="^(en|pt)$")


class Translation(BaseModel):
    model_config = example(
        {
            "review_id": 12,
            "source_language": "pt",
            "target_language": "en",
            "text": "The delivery was very late.",
            "machine_translated": True,
            "model": "local model",
        }
    )
    review_id: int
    source_language: str
    target_language: str
    text: str
    machine_translated: bool = True
    model: str


class OrdersPerCustomerBin(BaseModel):
    orders: int = Field(description="Number of valid orders; the last bin is open ended")
    open_ended: bool = False
    customers: int
    share: float | None


class OrdersPerCustomerResponse(BaseModel):
    model_config = example(
        {
            "period": {"date_from": "2018-01-01", "date_to": "2018-06-30"},
            "customers": 5000,
            "repeat_customers": 150,
            "repeat_share": 0.03,
            "bins": [{"orders": 1, "open_ended": False, "customers": 4850, "share": 0.97}],
            "note": "Customers are counted by their orders inside the selected range.",
        }
    )
    period: Period
    customers: int
    repeat_customers: int
    repeat_share: float | None
    bins: list[OrdersPerCustomerBin]
    note: str


class ScoreDistribution(BaseModel):
    model_config = example({"total": 4000, "average": 4.1, "counts": [200, 100, 300, 900, 2500]})
    total: int
    average: float | None
    counts: list[int] = Field(description="Reviews with 1, 2, 3, 4 and 5 stars")
