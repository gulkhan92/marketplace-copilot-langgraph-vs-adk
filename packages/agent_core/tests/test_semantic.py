import pytest
from agent_core.semantic import MetricQuerySpec, SemanticError, SemanticLayer


@pytest.fixture(scope="module")
def layer() -> SemanticLayer:
    return SemanticLayer.load()


def test_definitions_load_and_validate(layer: SemanticLayer) -> None:
    required = {
        "gmv", "net_revenue", "freight_revenue", "total_payment_value", "orders", "items_sold",
        "avg_order_value", "items_per_order", "unique_customers", "new_customers",
        "repeat_customers", "repeat_rate", "avg_installments", "delivery_days", "on_time_rate",
        "late_days", "carrier_handoff_days", "avg_review_score", "low_score_share",
        "written_review_rate", "positive_sentiment_share", "top_10pct_seller_revenue_share",
        "estimated_commission_revenue",
    }  # fmt: skip
    assert required <= set(layer.metrics)


def test_every_metric_compiles(layer: SemanticLayer) -> None:
    for name in layer.metrics:
        sql, params = layer.compile(MetricQuerySpec(metrics=[name]))
        assert sql.startswith("SELECT") and "LIMIT" in sql
        assert params == {}


def test_compile_with_dimensions_filters_and_dates(layer: SemanticLayer) -> None:
    spec = MetricQuerySpec(
        metrics=["gmv", "orders"],
        dimensions=["category"],
        filters={"state": ["SP", "RJ"]},
        date_from="2017-01-01",
        date_to="2017-12-31",
        grain="month",
        order_by="gmv",
        descending=True,
        limit=5,
    )
    sql, params = layer.compile(spec)
    assert "order_items_enriched" in sql
    assert "customer_state = ANY(%(f0)s)" in sql
    assert params["f0"] == ["SP", "RJ"]
    assert "GROUP BY 1, 2" in sql and sql.endswith("LIMIT 5")


def test_values_never_interpolated(layer: SemanticLayer) -> None:
    spec = MetricQuerySpec(metrics=["gmv"], filters={"state": ["SP'; DROP TABLE x;--"]})
    sql, params = layer.compile(spec)
    assert "DROP" not in sql
    assert "DROP" in params["f0"][0]


def test_incompatible_combination_is_rejected(layer: SemanticLayer) -> None:
    with pytest.raises(SemanticError):
        layer.compile(MetricQuerySpec(metrics=["avg_review_score", "gmv"], dimensions=["category"]))


def test_unknown_names_rejected(layer: SemanticLayer) -> None:
    with pytest.raises(SemanticError):
        layer.compile(MetricQuerySpec(metrics=["nope"]))
    with pytest.raises(SemanticError):
        layer.compile(MetricQuerySpec(metrics=["gmv"], dimensions=["nope"]))


def test_commission_parameter(layer: SemanticLayer) -> None:
    sql, _ = layer.compile(
        MetricQuerySpec(
            metrics=["estimated_commission_revenue"], parameters={"commission_rate": 0.15}
        )
    )
    assert "0.15" in sql


def test_seller_pareto_not_date_filterable(layer: SemanticLayer) -> None:
    with pytest.raises(SemanticError):
        layer.compile(
            MetricQuerySpec(metrics=["top_10pct_seller_revenue_share"], date_from="2017-01-01")
        )
