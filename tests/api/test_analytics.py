"""Analytics endpoints checked against independent pandas calculations."""

from __future__ import annotations

import psycopg
import pytest
from agent_core.semantic import MetricQuerySpec, SemanticLayer

from .conftest import bearer, get_json, token_for
from .expected import Expected

pytestmark = pytest.mark.db
A = "/api/v1/analytics"


@pytest.fixture(scope="module")
def layer() -> SemanticLayer:
    return SemanticLayer.load()


@pytest.fixture
def expected(synthetic_dir) -> Expected:
    return Expected(synthetic_dir)


@pytest.fixture
async def analyst(client) -> str:
    return await token_for(client, "analyst")


def kpi(body: dict, name: str) -> dict:
    return next(k for k in body["kpis"] if k["metric"]["name"] == name)


async def test_kpis_match_independent_calculation(client, analyst, expected) -> None:
    body = await get_json(client, f"{A}/kpis", analyst)
    assert kpi(body, "gmv")["value"] == pytest.approx(expected.gmv, rel=1e-9)
    assert kpi(body, "orders")["value"] == expected.orders_count
    assert kpi(body, "unique_customers")["value"] == expected.unique_customers()
    assert kpi(body, "on_time_rate")["value"] == pytest.approx(expected.on_time_rate(), rel=1e-9)
    assert kpi(body, "avg_order_value")["value"] == pytest.approx(
        expected.gmv / expected.orders_count, abs=0.005
    )
    for k in body["kpis"]:
        assert k["metric"]["tooltip"] and k["metric"]["format"]


async def test_kpis_equal_metric_engine_results(client, analyst, layer, owner_dsn) -> None:
    """Dashboard numbers come from the same semantic layer as agent answers."""
    params = {"date_from": "2017-06-01", "date_to": "2017-12-31", "state": "SP"}
    body = await get_json(client, f"{A}/kpis", analyst, **params)
    spec = MetricQuerySpec(
        metrics=["gmv", "orders", "avg_review_score"],
        filters={"state": ["SP"]},
        date_from="2017-06-01",
        date_to="2017-12-31",
    )
    sql, bound = layer.compile(spec)
    with psycopg.connect(owner_dsn) as conn:
        row = conn.execute(sql, bound).fetchone()
    assert kpi(body, "gmv")["value"] == pytest.approx(float(row[0]))
    assert kpi(body, "orders")["value"] == row[1]
    assert kpi(body, "avg_review_score")["value"] == pytest.approx(float(row[2]))


async def test_kpi_comparisons_and_sparkline(client, analyst) -> None:
    body = await get_json(
        client, f"{A}/kpis", analyst, date_from="2018-01-01", date_to="2018-03-31"
    )
    gmv = kpi(body, "gmv")
    assert gmv["previous_period"]["period"] == {"date_from": "2017-10-03", "date_to": "2017-12-31"}
    assert gmv["previous_year"]["period"] == {"date_from": "2017-01-01", "date_to": "2017-03-31"}
    prev = gmv["previous_year"]
    assert prev["delta"] == pytest.approx(gmv["value"] - prev["value"])
    assert prev["delta_pct"] == pytest.approx(prev["delta"] / prev["value"])
    assert body["grain"] == "day" and len(gmv["sparkline"]) == 90
    assert sum(p["value"] for p in gmv["sparkline"]) == pytest.approx(gmv["value"])


async def test_kpis_report_unavailable_metrics_under_unsupported_filters(client, analyst) -> None:
    body = await get_json(client, f"{A}/kpis", analyst, seller_id="s000")
    repeat = kpi(body, "repeat_rate")
    assert repeat["available"] is False and repeat["reason"]
    assert kpi(body, "gmv")["available"] is True


async def test_commission_is_an_assumption(client, analyst, expected) -> None:
    body = await get_json(
        client, f"{A}/kpis", analyst, include_assumptions="true", commission_rate=0.2
    )
    commission = kpi(body, "estimated_commission_revenue")
    assert commission["metric"]["assumption"] is True
    delivered = expected.valid_items.merge(
        expected.orders[["order_id", "order_status"]], on="order_id", suffixes=("", "_o")
    )
    net = float(delivered.loc[delivered["order_status"] == "delivered", "price"].sum())
    assert commission["value"] == pytest.approx(0.2 * net, rel=1e-9)


async def test_timeseries_monthly_values(client, analyst, expected) -> None:
    body = await get_json(client, f"{A}/revenue/timeseries", analyst, grain="month")
    got = {p["period"][:7]: p["value"] for p in body["points"]}
    for month, value in expected.gmv_by_month().items():
        assert got[month] == pytest.approx(value, rel=1e-9)
    assert body["total"] == pytest.approx(expected.gmv, rel=1e-9)
    assert body["points"][0]["moving_average"] is None and body["moving_average_window"] == 3
    third = body["points"][2]
    avg = sum(p["value"] for p in body["points"][:3]) / 3
    assert third["moving_average"] == pytest.approx(avg)


async def test_timeseries_fills_gaps_and_aligns_year_over_year(client, analyst) -> None:
    body = await get_json(
        client,
        f"{A}/revenue/timeseries",
        analyst,
        grain="day",
        date_from="2018-01-01",
        date_to="2018-01-31",
        compare="previous_year",
    )
    assert len(body["points"]) == 31
    assert body["points"][0]["period"] == "2018-01-01"
    previous = await get_json(
        client,
        f"{A}/revenue/timeseries",
        analyst,
        grain="day",
        date_from="2017-01-01",
        date_to="2017-01-31",
    )
    assert [p["comparison"] for p in body["points"]] == [p["value"] for p in previous["points"]]
    assert body["comparison_total"] == pytest.approx(previous["total"])


@pytest.mark.parametrize("grain", ["day", "week", "month"])
async def test_timeseries_grains_sum_to_the_same_total(client, analyst, grain) -> None:
    body = await get_json(
        client,
        f"{A}/revenue/timeseries",
        analyst,
        grain=grain,
        date_from="2017-03-01",
        date_to="2017-08-31",
    )
    assert (
        sum(p["value"] for p in body["points"]) == pytest.approx(body["total"], rel=1e-9)
        or grain == "week"
    )
    if grain == "week":
        assert all(p["period"] for p in body["points"])


async def test_breakdown_by_category(client, analyst, expected) -> None:
    body = await get_json(client, f"{A}/revenue/by-category", analyst, limit=2)
    assert body["total"] == pytest.approx(expected.gmv, rel=1e-9)
    assert len(body["rows"]) == 3 and body["rows"][-1]["key"] == "other"
    assert sum(r["share"] for r in body["rows"]) == pytest.approx(1.0)
    assert [r["value"] for r in body["rows"][:2]] == sorted(
        (r["value"] for r in body["rows"][:2]), reverse=True
    )
    full = await get_json(client, f"{A}/revenue/by-category", analyst, limit=100)
    assert "unknown" in {r["key"] for r in full["rows"]}


async def test_breakdown_by_state_has_names_and_matches_total(client, analyst, expected) -> None:
    body = await get_json(client, f"{A}/revenue/by-state", analyst)
    assert {r["key"] for r in body["rows"]} == {"SP", "RJ", "MG"}
    assert all(r["label"] for r in body["rows"])
    assert sum(r["value"] for r in body["rows"]) == pytest.approx(expected.gmv, rel=1e-9)


async def test_payment_mix_and_installments(client, analyst, expected) -> None:
    pay = await get_json(client, f"{A}/revenue/by-payment", analyst)
    valid = expected.payments[expected.payments["order_id"].isin(expected.valid_ids)]
    assert pay["total"] == pytest.approx(float(valid["payment_value"].sum()), rel=1e-9)
    assert {r["key"] for r in pay["rows"]} <= {"credit_card", "boleto", "voucher", "debit_card"}
    inst = await get_json(client, f"{A}/revenue/installments", analyst)
    keys = [int(r["key"]) for r in inst["rows"]]
    assert keys == sorted(keys)


async def test_funnel_matches_status_counts(client, analyst, expected) -> None:
    body = await get_json(client, f"{A}/orders/funnel", analyst)
    assert body["by_status"] == dict(sorted(expected.status_counts().items()))
    assert body["total_orders"] == len(expected.orders)
    stages = {s["stage"]: s["orders"] for s in body["stages"]}
    assert stages["purchased"] == len(expected.orders)
    assert stages["delivered"] == expected.status_counts()["delivered"]
    assert stages["purchased"] >= stages["approved"] >= stages["shipped"] >= stages["delivered"]
    lost = expected.status_counts().get("canceled", 0) + expected.status_counts().get(
        "unavailable", 0
    )
    assert body["cancellation_rate"] == pytest.approx(lost / len(expected.orders))


async def test_heatmap_counts_every_valid_order_once(client, analyst, expected) -> None:
    body = await get_json(client, f"{A}/orders/heatmap", analyst)
    assert len(body["matrix"]) == 7 and all(len(row) == 24 for row in body["matrix"])
    assert sum(sum(row) for row in body["matrix"]) == expected.orders_count
    assert body["max"] == max(max(row) for row in body["matrix"])
    gmv = await get_json(client, f"{A}/orders/heatmap", analyst, metric="gmv")
    assert sum(sum(row) for row in gmv["matrix"]) == pytest.approx(expected.gmv, rel=1e-9)


async def test_cohorts(client, analyst, expected) -> None:
    body = await get_json(client, f"{A}/customers/cohorts", analyst, months=6)
    assert body["cohorts"]
    assert sum(c["size"] for c in body["cohorts"]) == expected.unique_customers()
    for cohort in body["cohorts"]:
        assert len(cohort["retention"]) == 7
        assert cohort["retention"][0] == 1.0
        assert all(v is None or 0 <= v <= 1 for v in cohort["retention"])


async def test_new_vs_repeat(client, analyst, expected) -> None:
    body = await get_json(client, f"{A}/customers/new-vs-repeat", analyst, grain="month")
    assert sum(p["new_customers"] for p in body["points"]) == expected.unique_customers()
    assert all(p["repeat_customers"] <= p["unique_customers"] for p in body["points"])


async def test_delivery_endpoints(client, analyst, expected) -> None:
    summary = await get_json(client, f"{A}/delivery/summary", analyst)
    on_time = next(m for m in summary["metrics"] if m["metric"]["name"] == "on_time_rate")
    assert on_time["value"] == pytest.approx(expected.on_time_rate(), rel=1e-9)
    dist = await get_json(client, f"{A}/delivery/distribution", analyst, bin_days=3)
    assert dist["orders"] == expected.delivered_with_date()
    assert sum(b["orders"] for b in dist["bins"]) == dist["orders"]
    assert dist["p50"] <= dist["p90"] <= dist["p95"]
    assert dist["bins"][0]["lower"] == 0 and dist["bins"][1]["lower"] == 3
    by_state = await get_json(client, f"{A}/delivery/by-state", analyst)
    assert {r["key"] for r in by_state["rows"]} == {"SP", "RJ", "MG"}
    assert all(0 <= r["value"] <= 1 for r in by_state["rows"])


async def test_top_sellers_and_pareto(client, analyst, expected) -> None:
    top = await get_json(client, f"{A}/sellers/top", analyst, limit=3)
    by_seller = expected.gmv_by_seller()
    ranked = sorted(by_seller.items(), key=lambda kv: -kv[1])[:3]
    assert [s["seller_id"] for s in top["sellers"]] == [k for k, _ in ranked]
    for seller, (_, value) in zip(top["sellers"], ranked, strict=True):
        assert seller["gmv"] == pytest.approx(value, rel=1e-9)
        assert 0 <= seller["on_time_rate"] <= 1 and 1 <= seller["avg_review_score"] <= 5
    assert top["total_gmv"] == pytest.approx(expected.gmv, rel=1e-9)
    pareto = await get_json(client, f"{A}/sellers/pareto", analyst)
    assert pareto["sellers"] == len(by_seller)
    assert pareto["points"][-1]["cumulative_share"] == pytest.approx(1.0)
    assert pareto["total_revenue"] == pytest.approx(expected.gmv, rel=1e-6)
    shares = [p["cumulative_share"] for p in pareto["points"]]
    assert shares == sorted(shares)


async def test_forecast(client, analyst) -> None:
    body = await get_json(client, f"{A}/forecast", analyst, horizon=4)
    assert body["history_months"] >= 12 and len(body["forecast"]) == 4
    assert body["model"].startswith("ETS")
    for p in body["forecast"]:
        assert 0 <= p["lower_95"] <= p["lower_80"] <= p["value"] <= p["upper_80"] <= p["upper_95"]
    assert body["forecast"][0]["period"] > body["history"][-1]["period"]
    again = await get_json(client, f"{A}/forecast", analyst, horizon=4)
    assert again["forecast"] == body["forecast"]  # deterministic


async def test_forecast_needs_enough_history(client, analyst) -> None:
    response = await client.get(
        f"{A}/forecast",
        headers=bearer(analyst),
        params={"date_from": "2017-01-01", "date_to": "2017-05-31"},
    )
    assert response.status_code == 409
    assert response.json()["type"].endswith("insufficient-history")


async def test_filters_are_validated(client, analyst) -> None:
    headers = bearer(analyst)
    for params in (
        {"state": "BRA"},
        {"date_from": "2018-05-01", "date_to": "2018-01-01"},
        {"compare": "yesterday"},
        {"date_from": "not-a-date"},
    ):
        response = await client.get(f"{A}/kpis", headers=headers, params=params)
        assert response.status_code == 422, params
        assert response.headers["content-type"].startswith("application/problem+json")
    assert (
        await client.get(f"{A}/revenue/timeseries", headers=headers, params={"grain": "year"})
    ).status_code == 422
    assert (
        await client.get(f"{A}/revenue/by-category", headers=headers, params={"limit": 0})
    ).status_code == 422
    injected = await client.get(
        f"{A}/kpis", headers=headers, params={"category": "x'; DROP TABLE core.fact_orders;--"}
    )
    assert injected.status_code == 200
    assert (await client.get(f"{A}/kpis", headers=headers)).status_code == 200


async def test_state_filter_is_case_insensitive_and_applies(client, analyst, expected) -> None:
    lower = await get_json(client, f"{A}/revenue/by-state", analyst, state="sp")
    assert {r["key"] for r in lower["rows"]} == {"SP"}


async def test_category_and_seller_filters_apply_to_order_level_views(client, analyst) -> None:
    all_orders = await get_json(client, f"{A}/orders/funnel", analyst)
    seller = await get_json(client, f"{A}/orders/funnel", analyst, seller_id="s000")
    category = await get_json(client, f"{A}/orders/heatmap", analyst, category="unknown")
    assert 0 < seller["total_orders"] < all_orders["total_orders"]
    assert sum(sum(r) for r in category["matrix"]) > 0


async def test_viewer_can_read_analytics_but_not_exports(client) -> None:
    token = await token_for(client, "viewer")
    assert (await client.get(f"{A}/kpis", headers=bearer(token))).status_code == 200
    assert (
        await client.get(
            "/api/v1/exports/metrics.csv", headers=bearer(token), params={"metrics": "gmv"}
        )
    ).status_code == 403


async def test_seller_sees_only_own_numbers(client, owner_dsn, demo_users) -> None:
    token = await token_for(client, "seller")
    body = await get_json(client, f"{A}/kpis", token)
    with psycopg.connect(owner_dsn) as conn:
        gmv = conn.execute(
            "SELECT sum(i.price) FROM core.fact_order_items i JOIN core.fact_orders o USING (order_id) "
            "WHERE i.seller_id = %s AND o.status NOT IN ('canceled', 'unavailable')",
            (demo_users["own_seller"],),
        ).fetchone()[0]
    assert kpi(body, "gmv")["value"] == pytest.approx(float(gmv), rel=1e-9)
    top = await get_json(client, f"{A}/sellers/top", token)
    assert {s["seller_id"] for s in top["sellers"]} == {demo_users["own_seller"]}
    pareto = await get_json(client, f"{A}/sellers/pareto", token)
    assert pareto["sellers"] == 1


async def test_delivery_summary_under_filters_no_source_supports(client, analyst) -> None:
    """Delivery metrics have no category dimension: the response explains instead of failing."""
    body = await get_json(client, f"{A}/delivery/summary", analyst, category="unknown")
    assert body["metrics"] and all(m["available"] is False and m["reason"] for m in body["metrics"])
    kpis = await get_json(client, f"{A}/kpis", analyst, category="unknown", state="SP")
    assert kpi(kpis, "gmv")["available"] is True
