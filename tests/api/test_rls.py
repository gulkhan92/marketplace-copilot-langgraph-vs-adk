"""Row Level Security: a seller can never read another seller's rows, through the API,
through direct SQL as the API role, and through the agent SQL role."""

from __future__ import annotations

import json

import psycopg
import pytest

from .conftest import bearer, make_settings, token_for

pytestmark = pytest.mark.db


def app_user_dsn() -> str:
    from _common import Settings

    s, data = make_settings(), Settings()
    return f"postgresql://app_user:{data.app_user_password}@{s.postgres_host}:{s.postgres_port}/{s.postgres_db}"


def scoped(conn: psycopg.Connection, role: str | None, seller: str | None) -> None:
    conn.execute(
        "SELECT set_config('app.role', %s, true), set_config('app.seller_id', %s, true)",
        (role or "", seller or ""),
    )


@pytest.fixture
def totals(owner_dsn, demo_users) -> dict[str, int]:
    with psycopg.connect(owner_dsn) as conn:
        return {
            "items": conn.execute("SELECT count(*) FROM core.fact_order_items").fetchone()[0],
            "orders": conn.execute("SELECT count(*) FROM core.fact_orders").fetchone()[0],
            "sellers": conn.execute("SELECT count(*) FROM core.dim_seller").fetchone()[0],
        }


@pytest.fixture
def review_chunks(owner_dsn, demo_users):
    """Attributes two existing review chunks to the two sellers, restored after the test."""
    own, other = demo_users["own_seller"], demo_users["other_seller"]
    with psycopg.connect(owner_dsn) as conn:
        rows = conn.execute(
            "SELECT chunk_id, seller_id FROM rag.review_chunks ORDER BY chunk_id LIMIT 2"
        ).fetchall()
        assert len(rows) == 2, "the synthetic warehouse should contain review chunks"
        ids = [r[0] for r in rows]
        for chunk_id, seller in zip(ids, (own, other), strict=True):
            conn.execute(
                "UPDATE rag.review_chunks SET seller_id = %s WHERE chunk_id = %s",
                (seller, chunk_id),
            )
        conn.commit()
    yield ids
    with psycopg.connect(owner_dsn) as conn:
        for chunk_id, seller in rows:
            conn.execute(
                "UPDATE rag.review_chunks SET seller_id = %s WHERE chunk_id = %s",
                (seller, chunk_id),
            )
        conn.commit()


async def test_data_scope_endpoint_isolates_sellers(client, totals, demo_users) -> None:
    seller_a = (
        await client.get("/api/v1/me/data-scope", headers=bearer(await token_for(client, "seller")))
    ).json()
    seller_b = (
        await client.get(
            "/api/v1/me/data-scope", headers=bearer(await token_for(client, "seller_b"))
        )
    ).json()
    analyst = (
        await client.get(
            "/api/v1/me/data-scope", headers=bearer(await token_for(client, "analyst"))
        )
    ).json()
    assert analyst["order_items"] == totals["items"] and analyst["sellers"] == totals["sellers"]
    assert seller_a["sellers"] == seller_b["sellers"] == 1
    assert 0 < seller_a["order_items"] < totals["items"]
    assert 0 < seller_b["order_items"] < totals["items"]
    assert seller_a["orders"] < totals["orders"]
    assert seller_a["seller_id"] == demo_users["own_seller"]


async def test_seller_counts_equal_the_own_rows_in_the_warehouse(
    client, owner_dsn, demo_users
) -> None:
    with psycopg.connect(owner_dsn) as conn:
        items = conn.execute(
            "SELECT count(*) FROM core.fact_order_items WHERE seller_id = %s",
            (demo_users["own_seller"],),
        ).fetchone()[0]
        orders = conn.execute(
            "SELECT count(DISTINCT order_id) FROM core.fact_order_items WHERE seller_id = %s",
            (demo_users["own_seller"],),
        ).fetchone()[0]
    body = (
        await client.get("/api/v1/me/data-scope", headers=bearer(await token_for(client, "seller")))
    ).json()
    assert body["order_items"] == items and body["orders"] == orders


async def test_every_get_endpoint_hides_other_sellers_from_a_seller(
    client, demo_users, owner_dsn
) -> None:
    """Calls every parameterless GET endpoint as a seller and scans the responses for the
    identifiers of all other sellers. New endpoints are covered automatically."""
    with psycopg.connect(owner_dsn) as conn:
        others = [
            r[0]
            for r in conn.execute(
                "SELECT seller_id FROM core.dim_seller WHERE seller_id <> %s",
                (demo_users["own_seller"],),
            ).fetchall()
        ]
    assert others
    headers = bearer(await token_for(client, "seller"))
    schema = client.app.openapi()  # type: ignore[attr-defined]
    paths = [
        path
        for path, operations in schema["paths"].items()
        if "get" in operations
        and "{" not in path
        and "/health/" not in path
        and "/admin/" not in path
    ]
    assert "/api/v1/me/data-scope" in paths
    for path in paths:
        response = await client.get(path, headers=headers)
        assert response.status_code in (200, 403, 409, 422), (path, response.status_code)
        for other in others:
            assert other not in response.text, (path, other)


def test_direct_sql_as_the_api_role_is_filtered(warehouse, demo_users, totals) -> None:
    own, other = demo_users["own_seller"], demo_users["other_seller"]
    with psycopg.connect(app_user_dsn()) as conn:
        scoped(conn, "seller", own)
        assert {
            r[0]
            for r in conn.execute("SELECT DISTINCT seller_id FROM core.fact_order_items").fetchall()
        } == {own}
        assert (
            conn.execute(
                "SELECT count(*) FROM core.dim_seller WHERE seller_id = %s", (other,)
            ).fetchone()[0]
            == 0
        )
        # Orders, payments, reviews and customers are reachable only through the own items.
        assert (
            conn.execute("SELECT count(*) FROM core.fact_orders").fetchone()[0] < totals["orders"]
        )
        foreign_order = conn.execute(
            "SELECT count(*) FROM core.fact_orders o WHERE NOT EXISTS "
            "(SELECT 1 FROM core.fact_order_items i WHERE i.order_id = o.order_id)"
        ).fetchone()[0]
        assert foreign_order == 0
        for table in (
            "core.fact_payments",
            "core.fact_reviews",
            "core.dim_customer",
            "core.dim_product",
        ):
            visible = conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
            conn.rollback()
            scoped(conn, "admin", None)
            full = conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
            conn.rollback()
            scoped(conn, "seller", own)
            assert visible < full, table


@pytest.mark.parametrize(
    ("role", "seller"),
    [
        (None, None),
        ("", "s001"),
        ("seller", None),
        ("seller", ""),
        ("root", None),
        ("SELLER", "s001"),
        ("viewer ", None),
    ],
)
def test_missing_or_invalid_scope_returns_no_rows(warehouse, role, seller) -> None:
    with psycopg.connect(app_user_dsn()) as conn:
        scoped(conn, role, seller)
        for table in (
            "core.fact_order_items",
            "core.fact_orders",
            "core.dim_seller",
            "core.fact_reviews",
        ):
            assert conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == 0, (
                table,
                role,
                seller,
            )


def test_seller_id_alone_does_not_grant_access(warehouse, demo_users) -> None:
    with psycopg.connect(app_user_dsn()) as conn:
        scoped(conn, "viewer", demo_users["own_seller"])  # viewers are unrestricted by design
        full = conn.execute("SELECT count(*) FROM core.fact_order_items").fetchone()[0]
        conn.rollback()
        scoped(conn, None, demo_users["own_seller"])  # no role: the seller id is ignored
        assert conn.execute("SELECT count(*) FROM core.fact_order_items").fetchone()[0] == 0
    assert full > 0


def test_scope_does_not_leak_across_transactions(warehouse, demo_users) -> None:
    with psycopg.connect(app_user_dsn()) as conn:
        scoped(conn, "admin", None)
        assert conn.execute("SELECT count(*) FROM core.fact_order_items").fetchone()[0] > 0
        conn.commit()
        assert conn.execute("SELECT count(*) FROM core.fact_order_items").fetchone()[0] == 0


def test_the_api_role_cannot_write_warehouse_tables(warehouse) -> None:
    with psycopg.connect(app_user_dsn()) as conn:
        scoped(conn, "admin", None)
        for statement in (
            "DELETE FROM core.fact_order_items",
            "UPDATE core.fact_orders SET status = 'x'",
            "INSERT INTO core.dim_state (state_code, state_name, region) VALUES ('ZZ', 'x', 'x')",
        ):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                conn.execute(statement)
            conn.rollback()
            scoped(conn, "admin", None)


def test_agent_role_sees_only_the_scoped_seller_through_analytics_views(
    warehouse, demo_users, agent_dsn
) -> None:
    own = demo_users["own_seller"]
    with psycopg.connect(agent_dsn) as conn:
        scoped(conn, "seller", own)
        sellers = {
            r[0]
            for r in conn.execute(
                "SELECT DISTINCT seller_id FROM analytics.order_items_enriched"
            ).fetchall()
        }
        assert sellers == {own}
        top = conn.execute("SELECT count(*) FROM analytics.seller_pareto").fetchone()[0]
        assert top <= 1
        conn.rollback()
        scoped(conn, None, None)
        for view in (
            "order_items_enriched",
            "orders_enriched",
            "reviews_enriched",
            "payments_enriched",
        ):
            assert conn.execute(f"SELECT count(*) FROM analytics.{view}").fetchone()[0] == 0, view
        conn.rollback()
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("SELECT 1 FROM core.fact_order_items LIMIT 1")
        conn.rollback()
        for table in ("rag.review_chunks", "app.users", "app.refresh_tokens"):
            with pytest.raises((psycopg.errors.InsufficientPrivilege,)):
                conn.execute(f"SELECT 1 FROM {table} LIMIT 1")
            conn.rollback()


def test_agent_role_aggregates_match_the_seller_totals(
    warehouse, demo_users, agent_dsn, owner_dsn
) -> None:
    own = demo_users["own_seller"]
    with psycopg.connect(owner_dsn) as conn:
        expected = conn.execute(
            "SELECT count(*), sum(price) FROM core.fact_order_items WHERE seller_id = %s", (own,)
        ).fetchone()
    with psycopg.connect(agent_dsn) as conn:
        scoped(conn, "seller", own)
        got = conn.execute(
            "SELECT count(*), sum(price) FROM analytics.order_items_enriched"
        ).fetchone()
    assert got == expected


def test_review_chunks_and_enrichment_follow_the_seller(
    warehouse, demo_users, review_chunks, owner_dsn
) -> None:
    own = demo_users["own_seller"]
    with psycopg.connect(owner_dsn) as conn:
        conn.execute(
            "INSERT INTO rag.review_sentiment (chunk_id, label, score, model) "
            "SELECT chunk_id, 'positive', 0.9, 'test' FROM rag.review_chunks WHERE chunk_id = ANY(%s)",
            (review_chunks,),
        )
        conn.commit()
    try:
        with psycopg.connect(app_user_dsn()) as conn:
            scoped(conn, "seller", own)
            visible = {
                r[0]
                for r in conn.execute("SELECT DISTINCT seller_id FROM rag.review_chunks").fetchall()
            }
            assert visible == {own}
            assert (
                conn.execute(
                    "SELECT count(*) FROM rag.review_sentiment WHERE model = 'test'"
                ).fetchone()[0]
                == 1
            )
            conn.rollback()
            scoped(conn, "analyst", None)
            assert (
                conn.execute(
                    "SELECT count(*) FROM rag.review_sentiment WHERE model = 'test'"
                ).fetchone()[0]
                == 2
            )
    finally:
        with psycopg.connect(owner_dsn) as conn:
            conn.execute("DELETE FROM rag.review_sentiment WHERE model = 'test'")
            conn.commit()


def test_owner_role_keeps_full_access_for_maintenance(warehouse, owner_dsn, totals) -> None:
    with psycopg.connect(owner_dsn) as conn:
        assert (
            conn.execute("SELECT count(*) FROM core.fact_order_items").fetchone()[0]
            == totals["items"]
        )


def test_tables_force_row_level_security(warehouse, owner_dsn) -> None:
    with psycopg.connect(owner_dsn) as conn:
        rows = conn.execute(
            "SELECT n.nspname || '.' || c.relname, c.relrowsecurity, c.relforcerowsecurity "
            "FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
            "WHERE c.relkind = 'r' AND c.relrowsecurity"
        ).fetchall()
    protected = {r[0] for r in rows}
    required = {"core.fact_order_items", "core.fact_orders", "rag.review_chunks"}
    assert required <= protected
    assert all(r[2] for r in rows), json.dumps([r[0] for r in rows if not r[2]])


def test_downgrade_removes_policies_and_upgrade_restores_them(warehouse, owner_dsn) -> None:
    import os
    import subprocess
    import sys
    from pathlib import Path

    api = Path(__file__).resolve().parents[2] / "apps" / "api"
    env = dict(os.environ)

    def run(*args: str) -> None:
        subprocess.run(
            [sys.executable, "-m", "alembic", *args],
            cwd=api,
            env=env,
            check=True,
            capture_output=True,
        )

    run("downgrade", "0003")
    with psycopg.connect(owner_dsn) as conn:
        assert (
            conn.execute(
                "SELECT count(*) FROM pg_policies WHERE schemaname IN ('core', 'rag')"
            ).fetchone()[0]
            == 0
        )
    run("upgrade", "head")
    with psycopg.connect(owner_dsn) as conn:
        assert (
            conn.execute(
                "SELECT count(*) FROM pg_policies WHERE schemaname IN ('core', 'rag')"
            ).fetchone()[0]
            >= 10
        )
