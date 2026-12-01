"""Warehouse tests on the synthetic dataset. Require a test database (marker: db)."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest
from _common import connect
from agent_core.semantic import MetricQuerySpec, SemanticLayer

pytestmark = pytest.mark.db


def test_reconciliation_checks_pass(warehouse) -> None:
    failed = [c for c in warehouse if not c.ok]
    assert not failed, failed


def test_gmv_matches_independent_pandas_calculation(warehouse, synthetic_dir: Path) -> None:
    orders = pd.read_csv(synthetic_dir / "olist_orders_dataset.csv")
    items = pd.read_csv(synthetic_dir / "olist_order_items_dataset.csv")
    valid = orders[~orders["order_status"].isin(["canceled", "unavailable"])]
    expected = items[items["order_id"].isin(valid["order_id"])]["price"].sum()
    layer = SemanticLayer.load()
    sql, params = layer.compile(MetricQuerySpec(metrics=["gmv"]))
    with connect() as conn:
        actual = float(conn.execute(sql, params).fetchone()[0])
    assert actual == pytest.approx(expected, abs=0.01)


def test_monthly_orders_match_pandas(warehouse, synthetic_dir: Path) -> None:
    orders = pd.read_csv(
        synthetic_dir / "olist_orders_dataset.csv", parse_dates=["order_purchase_timestamp"]
    )
    valid = orders[~orders["order_status"].isin(["canceled", "unavailable"])]
    expected = valid.groupby(valid["order_purchase_timestamp"].dt.to_period("M")).size()
    layer = SemanticLayer.load()
    sql, params = layer.compile(MetricQuerySpec(metrics=["orders"], grain="month"))
    with connect() as conn:
        rows = conn.execute(sql, params).fetchall()
    assert {pd.Period(r[0], "M"): r[1] for r in rows} == expected.to_dict()


def test_every_metric_executes(warehouse) -> None:
    layer = SemanticLayer.load()
    with connect() as conn:
        for name in layer.metrics:
            sql, params = layer.compile(MetricQuerySpec(metrics=[name]))
            assert conn.execute(sql, params).fetchall() is not None, name


def test_every_metric_executes_with_grain_where_supported(warehouse) -> None:
    layer = SemanticLayer.load()
    with connect() as conn:
        for name in layer.metrics:
            spec = MetricQuerySpec(metrics=[name], grain="month")
            try:
                sql, params = layer.compile(spec)
            except ValueError:
                continue
            conn.execute(sql, params).fetchall()


def test_source_data_quirks_are_handled(warehouse) -> None:
    with connect() as conn:
        # repeated review_id across two orders keeps both rows
        assert (
            conn.execute(
                "SELECT count(*) FROM core.fact_reviews WHERE review_id = 'r_dup'"
            ).fetchone()[0]
            == 2
        )
        # null category becomes unknown, untranslated category keeps its Portuguese name
        cats = {r[0] for r in conn.execute("SELECT category_en FROM core.dim_product")}
        assert "unknown" in cats and "categoria_sem_traducao" in cats and "health_beauty" in cats
        # delivered order without a delivery date has no on-time flag
        row = conn.execute(
            "SELECT count(*) FROM analytics.orders_enriched WHERE is_delivered AND is_on_time IS NULL"
        ).fetchone()
        assert row[0] > 0


def test_each_customer_has_at_most_one_first_order(warehouse) -> None:
    with connect() as conn:
        bad = conn.execute(
            "SELECT customer_unique_id FROM analytics.orders_enriched WHERE is_first_order "
            "GROUP BY 1 HAVING count(*) > 1"
        ).fetchall()
    assert not bad


def test_on_time_uses_calendar_date_comparison(warehouse) -> None:
    with connect() as conn:
        mismatches = conn.execute(
            "SELECT count(*) FROM analytics.orders_enriched e JOIN core.fact_orders o USING (order_id) "
            "WHERE e.is_on_time IS NOT NULL "
            "AND e.is_on_time <> (o.delivered_customer_ts::date <= o.estimated_delivery_ts::date)"
        ).fetchone()[0]
    assert mismatches == 0


def test_review_chunks_only_for_written_reviews(warehouse) -> None:
    with connect() as conn:
        n_chunks = conn.execute("SELECT count(*) FROM rag.review_chunks").fetchone()[0]
        n_text = conn.execute("SELECT count(*) FROM core.fact_reviews WHERE has_text").fetchone()[0]
    assert n_chunks == n_text > 0


def test_all_analytics_columns_are_documented(warehouse) -> None:
    with connect() as conn:
        undocumented = conn.execute(
            """SELECT c.relname, a.attname FROM pg_class c
               JOIN pg_namespace n ON n.oid = c.relnamespace AND n.nspname = 'analytics'
               JOIN pg_attribute a ON a.attrelid = c.oid AND a.attnum > 0 AND NOT a.attisdropped
               WHERE c.relkind = 'v' AND col_description(c.oid, a.attnum) IS NULL"""
        ).fetchall()
        views_without_comment = conn.execute(
            """SELECT c.relname FROM pg_class c
               JOIN pg_namespace n ON n.oid = c.relnamespace AND n.nspname = 'analytics'
               WHERE c.relkind = 'v' AND obj_description(c.oid, 'pg_class') IS NULL"""
        ).fetchall()
    assert not undocumented and not views_without_comment


def test_agent_role_can_only_read_analytics(warehouse) -> None:
    import psycopg
    from _common import Settings

    s = Settings()
    dsn = f"postgresql://agent_ro:{s.agent_ro_password}@{s.postgres_host}:{s.postgres_port}/{s.postgres_db}"
    with psycopg.connect(dsn) as conn:
        conn.execute("SELECT set_config('app.role', 'analyst', true)")
        assert conn.execute("SELECT count(*) FROM analytics.orders_enriched").fetchone()[0] > 0
        conn.rollback()
        # Without a scope Row Level Security returns no rows.
        assert conn.execute("SELECT count(*) FROM analytics.orders_enriched").fetchone()[0] == 0
        conn.rollback()
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("SELECT 1 FROM core.fact_orders LIMIT 1")


def test_dim_date_marks_black_friday(warehouse) -> None:
    with connect() as conn:
        row = conn.execute(
            "SELECT date_key FROM core.dim_date WHERE holiday_name = 'Black Friday' AND year = 2017"
        ).fetchone()
    assert str(row[0]) == "2017-11-24"
