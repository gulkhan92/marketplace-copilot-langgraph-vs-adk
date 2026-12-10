"""Tools without any agent framework, against the migrated test warehouse."""

from __future__ import annotations

import psycopg
import pytest
from agent_core.guards import BLOCKED_COLUMNS
from agent_core.schemas import RunContext
from agent_core.semantic import MetricQuerySpec
from agent_core.tools import (
    ReviewFilters,
    ToolError,
    forecast_revenue,
    get_review_stats,
    get_review_topics,
    list_metrics,
    run_guarded_sql,
    run_metric_query,
    scoped_connection,
    search_reviews,
)
from expected import Expected

pytestmark = pytest.mark.db


@pytest.fixture
def expected(synthetic_dir) -> Expected:
    return Expected(synthetic_dir)


# Metric catalogue and structured queries -----------------------------------------------------


def test_list_metrics_describes_every_metric(env, analyst) -> None:
    entries = list_metrics(analyst, env)
    names = {e.name for e in entries}
    assert {"gmv", "orders", "on_time_rate", "estimated_commission_revenue"} <= names
    gmv = next(e for e in entries if e.name == "gmv")
    assert "state" in gmv.dimensions and gmv.description
    assert next(e for e in entries if e.name == "estimated_commission_revenue").assumption


def test_viewers_cannot_use_any_tool(env) -> None:
    viewer = RunContext(role="viewer")
    with pytest.raises(ToolError):
        list_metrics(viewer, env)
    with pytest.raises(ToolError):
        run_metric_query(viewer, {"metrics": ["gmv"]}, env)
    with pytest.raises(ToolError):
        search_reviews(viewer, "entrega", env=env)


def test_metric_query_matches_independent_calculation(env, analyst, expected) -> None:
    result = run_metric_query(analyst, MetricQuerySpec(metrics=["gmv", "orders"]), env)
    assert result.rows[0]["gmv"] == pytest.approx(expected.gmv, rel=1e-9)
    assert result.rows[0]["orders"] == expected.orders_count
    by_state = run_metric_query(analyst, {"metrics": ["gmv"], "dimensions": ["state"]}, env)
    assert sum(r["gmv"] for r in by_state.rows) == pytest.approx(expected.gmv, rel=1e-9)
    assert not (set(by_state.columns) & BLOCKED_COLUMNS)


def test_metric_query_rejects_unknown_names_and_bad_shapes(env, analyst) -> None:
    for spec in (
        {"metrics": ["nonsense"]},
        {"metrics": ["gmv"], "dimensions": ["secret_column"]},
        {"metrics": ["gmv"], "filters": {"password": ["x"]}},
        {"metrics": []},
        {"metrics": ["gmv"], "limit": 10**9},
        {"metrics": ["total_payment_value", "on_time_rate"], "dimensions": ["payment_type"]},
        {"metrics": ["gmv"], "date_from": "2018-05-01", "date_to": "2018-01-01"},
    ):
        with pytest.raises(ToolError):
            run_metric_query(analyst, spec, env)


def test_values_in_filters_are_bound_parameters(env, analyst) -> None:
    result = run_metric_query(
        analyst,
        {"metrics": ["gmv"], "filters": {"state": ["SP'; DROP TABLE core.fact_orders; --"]}},
        env,
    )
    assert result.rows[0]["gmv"] is None
    assert run_metric_query(analyst, {"metrics": ["orders"]}, env).rows[0]["orders"] > 0


def test_results_are_size_limited(env, analyst) -> None:
    small = type(env)(
        settings=env.settings.model_copy(update={"max_result_rows": 3}), layer=env.layer
    )
    result = run_metric_query(analyst, {"metrics": ["gmv"], "dimensions": ["category"]}, small)
    assert len(result.rows) <= 3 and result.row_count >= len(result.rows)
    tiny = type(env)(
        settings=env.settings.model_copy(update={"max_tool_chars": 60}), layer=env.layer
    )
    cut = run_metric_query(analyst, {"metrics": ["gmv"], "dimensions": ["category"]}, tiny)
    assert cut.truncated and len(cut.rows) < cut.row_count


def test_seller_scope_applies_to_metric_queries(env, seller_ctx, sellers, owner_conn_dsn) -> None:
    result = run_metric_query(seller_ctx, {"metrics": ["gmv"], "dimensions": ["seller_id"]}, env)
    assert [r["seller_id"] for r in result.rows] == [sellers["own"]]
    with psycopg.connect(owner_conn_dsn) as conn:
        own = conn.execute(
            "SELECT sum(i.price) FROM core.fact_order_items i JOIN core.fact_orders o USING (order_id) "
            "WHERE i.seller_id = %s AND o.status NOT IN ('canceled', 'unavailable')",
            (sellers["own"],),
        ).fetchone()[0]
    assert result.rows[0]["gmv"] == pytest.approx(float(own))
    total = run_metric_query(seller_ctx, {"metrics": ["gmv"]}, env)
    assert total.rows[0]["gmv"] == pytest.approx(float(own))
    other = run_metric_query(
        seller_ctx, {"metrics": ["gmv"], "filters": {"seller_id": [sellers["other"]]}}, env
    )
    assert other.rows[0]["gmv"] is None  # another seller's data is not visible


@pytest.mark.parametrize(
    ("db_role", "statement", "error"),
    [
        ("agent_ro", "CREATE TEMP TABLE leak AS SELECT 1", psycopg.errors.Error),
        (
            "agent_ro",
            "SELECT 1 FROM rag.review_chunks LIMIT 1",
            psycopg.errors.InsufficientPrivilege,
        ),
        (
            "agent_reviews",
            "SELECT 1 FROM core.fact_orders LIMIT 1",
            psycopg.errors.InsufficientPrivilege,
        ),
        (
            "agent_reviews",
            "SELECT 1 FROM analytics.orders_enriched LIMIT 1",
            psycopg.errors.InsufficientPrivilege,
        ),
        ("agent_reviews", "SELECT 1 FROM app.users LIMIT 1", psycopg.errors.InsufficientPrivilege),
        ("agent_reviews", "UPDATE rag.review_chunks SET score = 1", psycopg.errors.Error),
    ],
)
def test_agent_connections_are_read_only_and_least_privilege(
    env, analyst, db_role, statement, error
) -> None:
    with scoped_connection(env, analyst, db_role) as conn, pytest.raises(error):
        conn.execute(statement)


# Guarded SQL -----------------------------------------------------------------------------------


def test_guarded_sql_runs_a_valid_select(env, analyst, expected) -> None:
    result = run_guarded_sql(
        analyst,
        "SELECT customer_state, SUM(price) AS gmv FROM analytics.order_items_enriched "
        "WHERE is_valid GROUP BY customer_state ORDER BY gmv DESC",
        env,
    )
    assert sum(r["gmv"] for r in result.rows) == pytest.approx(expected.gmv, rel=1e-9)
    assert result.sql.upper().endswith("LIMIT 1000") or "LIMIT" in result.sql.upper()


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT 1; SELECT * FROM core.dim_customer",
        "DELETE FROM core.fact_orders",
        "SELECT * FROM app.users",
        "SELECT pg_read_file('/etc/passwd')",
        "SELECT set_config('app.role', 'admin', true)",
        "SELECT order_id FROM core.fact_orders",
        "SELECT customer_unique_id FROM analytics.orders_enriched",
        "SELECT order_id FROM analytics.orders_enriched WHERE 1=1; DROP TABLE x",
        "SELECT order_id FROM analytics.orders_enriched UNION SELECT order_id FROM analytics.orders_enriched",
    ],
)
def test_guarded_sql_rejects_attacks(env, analyst, sql) -> None:
    with pytest.raises(ToolError):
        run_guarded_sql(analyst, sql, env)


def test_guarded_sql_respects_the_scope_and_the_limit(env, seller_ctx, sellers) -> None:
    result = run_guarded_sql(
        seller_ctx,
        "SELECT seller_id, SUM(price) AS gmv FROM analytics.order_items_enriched GROUP BY seller_id",
        env,
    )
    assert [r["seller_id"] for r in result.rows] == [sellers["own"]]
    limited = run_guarded_sql(
        seller_ctx, "SELECT order_id FROM analytics.order_items_enriched LIMIT 5", env
    )
    assert len(limited.rows) <= 5


def test_guarded_sql_statement_timeout(env, analyst) -> None:
    quick = type(env)(
        settings=env.settings.model_copy(update={"statement_timeout_ms": 50}), layer=env.layer
    )
    heavy = (
        "SELECT count(*) AS n FROM analytics.order_items_enriched a, analytics.order_items_enriched b, "
        "analytics.order_items_enriched c WHERE a.price + b.price + c.price > 0"
    )
    with pytest.raises(ToolError, match="too long"):
        run_guarded_sql(analyst, heavy, quick)


# Reviews ---------------------------------------------------------------------------------------


def test_search_reviews_finds_matching_text(env, analyst) -> None:
    out = search_reviews(analyst, "atrasou entrega", env=env)
    assert out.citations and out.mode_used == "keyword"
    assert all(
        "atras" in c.excerpt.lower() or "entrega" in c.excerpt.lower() for c in out.citations
    )
    assert all(c.review_id > 0 and c.language == "pt" for c in out.citations)
    assert (
        len(search_reviews(analyst, "atrasou OR entrega OR produto", limit=2, env=env).citations)
        <= 2
    )


def test_search_reviews_filters_and_validation(env, analyst) -> None:
    low = search_reviews(analyst, "produto", ReviewFilters(score_max=2), 10, env)
    assert low.citations and all(c.score <= 2 for c in low.citations)
    for bad in ("", "a", "x" * 301):
        with pytest.raises(ToolError):
            search_reviews(analyst, bad, env=env)
    with pytest.raises(ToolError):
        search_reviews(analyst, "produto", {"score_max": 99, "sentiment": ["angry"]}, env=env)
    out = search_reviews(analyst, "'; DROP TABLE rag.review_chunks; --", env=env)
    assert out.citations == []


def test_search_reviews_is_scoped_to_the_seller(env, seller_ctx, sellers, owner_conn_dsn) -> None:
    out = search_reviews(seller_ctx, "produto", limit=10, env=env)
    ids = [c.review_id for c in out.citations]
    assert ids
    with psycopg.connect(owner_conn_dsn) as conn:
        owners = {
            r[0]
            for r in conn.execute(
                "SELECT seller_id FROM rag.review_chunks WHERE chunk_id = ANY(%s)", (ids,)
            )
        }
    assert owners == {sellers["own"]}


def test_review_excerpts_are_scrubbed(env, analyst, owner_conn_dsn) -> None:
    with psycopg.connect(owner_conn_dsn) as conn:
        chunk = conn.execute(
            "SELECT chunk_id, text FROM rag.review_chunks ORDER BY chunk_id LIMIT 1"
        ).fetchone()
        conn.execute(
            "UPDATE rag.review_chunks SET text = 'Entrega horrivel, falar com ana@example.com ou (11) 91234-5678' WHERE chunk_id = %s",
            (chunk[0],),
        )
        conn.commit()
    try:
        out = search_reviews(analyst, "horrivel", env=env)
        text = " ".join(c.excerpt for c in out.citations)
        assert text and "ana@example.com" not in text and "91234-5678" not in text
    finally:
        with psycopg.connect(owner_conn_dsn) as conn:
            conn.execute(
                "UPDATE rag.review_chunks SET text = %s WHERE chunk_id = %s", (chunk[1], chunk[0])
            )
            conn.commit()


def test_review_stats_and_topics(env, analyst, enrichment, owner_conn_dsn) -> None:
    with psycopg.connect(owner_conn_dsn) as conn:
        total, low = conn.execute(
            "SELECT count(*), count(*) FILTER (WHERE score <= 2) FROM rag.review_chunks"
        ).fetchone()
    stats = get_review_stats(analyst, env=env)
    assert stats.reviews == total and stats.low_score_share == pytest.approx(low / total, abs=1e-4)
    assert 0 <= stats.positive_share <= 1
    topics = get_review_topics(analyst, env=env)
    by_label = {t.label: t for t in topics}
    assert (
        by_label["delivery delay"].reviews == low
        and by_label["delivery delay"].negative_share == 1.0
    )
    with pytest.raises(ToolError):
        get_review_stats(analyst, {"state": 5}, env)


def test_review_tools_are_scoped(env, seller_ctx, sellers, enrichment, owner_conn_dsn) -> None:
    with psycopg.connect(owner_conn_dsn) as conn:
        own = conn.execute(
            "SELECT count(*) FROM rag.review_chunks WHERE seller_id = %s", (sellers["own"],)
        ).fetchone()[0]
    assert get_review_stats(seller_ctx, env=env).reviews == own
    assert sum(t.reviews for t in get_review_topics(seller_ctx, env=env)) == own


# Forecast --------------------------------------------------------------------------------------


def test_forecast_returns_intervals_and_the_indicative_note(env, analyst) -> None:
    out = forecast_revenue(analyst, "gmv", 4, env=env)
    assert len(out.forecast) == 4 and out.history_months >= 12 and "Indicative only" in out.note
    for row in out.forecast:
        assert (
            0
            <= row["lower_95"]
            <= row["lower_80"]
            <= row["value"]
            <= row["upper_80"]
            <= row["upper_95"]
        )
    assert forecast_revenue(analyst, "gmv", 4, env=env).forecast == out.forecast


def test_forecast_validation(env, analyst) -> None:
    with pytest.raises(ToolError):
        forecast_revenue(analyst, "avg_review_score", 3, env=env)  # type: ignore[arg-type]
    for horizon in (0, 13):
        with pytest.raises(ToolError):
            forecast_revenue(analyst, "gmv", horizon, env=env)
    with pytest.raises(ToolError):
        forecast_revenue(analyst, "gmv", 3, {"state": ["ZZ"]}, env)
