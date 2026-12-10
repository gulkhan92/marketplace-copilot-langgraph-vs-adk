"""Database roles: which connection serves which caller, and what each role may do."""

from __future__ import annotations

import psycopg
import pytest
from sqlalchemy import text

from .conftest import make_settings

pytestmark = pytest.mark.db


def full_dsn() -> str:
    from _common import Settings

    s, data = make_settings(), Settings()
    return (
        f"postgresql://app_full:{data.app_full_password}"
        f"@{s.postgres_host}:{s.postgres_port}/{s.postgres_db}"
    )


async def current_user(db, role: str, seller: str | None = None) -> str:
    async with db.scoped(role, seller) as session:
        return (await session.execute(text("SELECT current_user"))).scalar_one()


async def test_unrestricted_roles_use_app_full_and_sellers_use_app_user(client) -> None:
    db = client.app.state.db
    assert await current_user(db, "admin") == "app_full"
    assert await current_user(db, "analyst") == "app_full"
    assert await current_user(db, "viewer") == "app_full"
    assert await current_user(db, "seller", "s000") == "app_user"


def test_app_full_attributes(warehouse, owner_dsn) -> None:
    with psycopg.connect(owner_dsn) as conn:
        row = conn.execute(
            "SELECT rolsuper, rolbypassrls, rolcreaterole, rolcreatedb FROM pg_roles "
            "WHERE rolname = 'app_full'"
        ).fetchone()
        owned = conn.execute(
            "SELECT count(*) FROM pg_class c JOIN pg_roles r ON r.oid = c.relowner "
            "WHERE r.rolname = 'app_full'"
        ).fetchone()[0]
        app_user = conn.execute(
            "SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = 'app_user'"
        ).fetchone()
        agent = conn.execute(
            "SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = 'agent_ro'"
        ).fetchone()
    assert row == (False, True, False, False) and owned == 0
    assert app_user == (False, False) and agent == (False, False)


def test_app_full_reads_everything_but_writes_nothing_in_the_warehouse(warehouse) -> None:
    with psycopg.connect(full_dsn()) as conn:
        assert conn.execute("SELECT count(*) FROM core.fact_order_items").fetchone()[0] > 0
        for statement in (
            "DELETE FROM core.fact_order_items",
            "UPDATE core.fact_orders SET status = 'x'",
            "DROP TABLE core.fact_orders",
            "TRUNCATE core.fact_orders CASCADE",
        ):
            with pytest.raises(psycopg.errors.Error):
                conn.execute(statement)
            conn.rollback()
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("DELETE FROM app.audit_log")


VIEWS = [
    "order_items_enriched",
    "orders_enriched",
    "payments_enriched",
    "reviews_enriched",
    "seller_orders_enriched",
    "seller_pareto",
]


def test_unscoped_views_hold_the_same_rows_as_the_scoped_views(warehouse, owner_dsn) -> None:
    """analytics_full is a copy of analytics for roles that read every row. Under an
    unrestricted scope both must return identical content."""
    with psycopg.connect(owner_dsn) as conn:
        for view in VIEWS:
            conn.execute("SELECT set_config('app.role', 'admin', true)")
            scoped = conn.execute(f"SELECT count(*) FROM analytics.{view}").fetchone()[0]
            full = conn.execute(f"SELECT count(*) FROM analytics_full.{view}").fetchone()[0]
            assert scoped == full > 0, view
            columns_sql = (
                "SELECT a.attname FROM pg_attribute a JOIN pg_class c ON c.oid = a.attrelid "
                "JOIN pg_namespace n ON n.oid = c.relnamespace "
                "WHERE n.nspname = %s AND c.relname = %s AND a.attnum > 0 AND NOT a.attisdropped"
            )
            columns = {r[0] for r in conn.execute(columns_sql, ("analytics", view))}
            full_columns = {r[0] for r in conn.execute(columns_sql, ("analytics_full", view))}
            assert columns == full_columns, view
            conn.rollback()


def test_only_app_full_can_read_the_unscoped_views(warehouse, agent_dsn) -> None:
    from .test_rls import app_user_dsn

    for dsn in (app_user_dsn(), agent_dsn):
        with (
            psycopg.connect(dsn) as conn,
            pytest.raises(psycopg.errors.InsufficientPrivilege),
        ):
            conn.execute("SELECT 1 FROM analytics_full.orders_enriched LIMIT 1")
    with psycopg.connect(full_dsn()) as conn:
        assert conn.execute("SELECT count(*) FROM analytics_full.orders_enriched").fetchone()[0] > 0


async def test_requests_use_the_matching_views(client) -> None:
    db = client.app.state.db
    async with db.scoped("analyst", None) as session:
        assert session.info["unscoped_views"] is True
    async with db.scoped("seller", "s000") as session:
        assert session.info["unscoped_views"] is False
