"""Migrations are safe to run twice and reversible one step at a time. The `warehouse` fixture
already proves a clean `downgrade base` then `upgrade head`; these tests cover the cases an
operator meets: running the upgrade again, and stepping back one revision and forward again."""

from __future__ import annotations

import hashlib
import os
import subprocess
import sys
from pathlib import Path

import psycopg
import pytest

pytestmark = pytest.mark.db
API = Path(__file__).resolve().parents[1] / "apps" / "api"
SCHEMAS = ("raw", "core", "app", "rag", "analytics")


@pytest.fixture(scope="module")
def owner_conn_dsn(warehouse) -> str:
    from _common import Settings

    return Settings().owner_dsn()


def alembic(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=API,
        env=dict(os.environ),
        check=True,
        capture_output=True,
        text=True,
    )


def fingerprint(dsn: str) -> str:
    """A hash of the tables, columns, indexes, policies and grants of the application schemas."""
    queries = {
        "columns": "SELECT table_schema, table_name, column_name, data_type, is_nullable FROM information_schema.columns WHERE table_schema = ANY(%s) ORDER BY 1, 2, 3",
        "indexes": "SELECT schemaname, tablename, indexname FROM pg_indexes WHERE schemaname = ANY(%s) ORDER BY 1, 2, 3",
        "policies": "SELECT schemaname, tablename, policyname, cmd FROM pg_policies WHERE schemaname = ANY(%s) ORDER BY 1, 2, 3",
        "grants": "SELECT table_schema, table_name, grantee, privilege_type FROM information_schema.role_table_grants WHERE table_schema = ANY(%s) AND grantee NOT IN ('app_owner') ORDER BY 1, 2, 3, 4",
        "views": "SELECT schemaname, matviewname FROM pg_matviews WHERE schemaname = ANY(%s) ORDER BY 1, 2",
    }
    digest = hashlib.sha256()
    with psycopg.connect(dsn) as conn:
        for name, sql in queries.items():
            rows = conn.execute(sql, (list(SCHEMAS),)).fetchall()
            digest.update(name.encode() + repr(rows).encode())
    return digest.hexdigest()


def test_upgrade_head_twice_changes_nothing(warehouse, owner_conn_dsn) -> None:
    before = fingerprint(owner_conn_dsn)
    result = alembic("upgrade", "head")
    assert "Running upgrade" not in result.stderr + result.stdout
    assert fingerprint(owner_conn_dsn) == before


def test_the_database_is_at_the_single_head(warehouse) -> None:
    heads = alembic("heads").stdout.split()
    current = alembic("current").stdout.split()
    assert heads and len(set(h for h in heads if h[0].isdigit())) == 1
    assert current[0] == heads[0]


def test_the_newest_revision_steps_back_and_forward_to_the_same_schema(
    warehouse, owner_conn_dsn
) -> None:
    before = fingerprint(owner_conn_dsn)
    alembic("downgrade", "-1")
    assert fingerprint(owner_conn_dsn) != before  # the step really changed something
    alembic("upgrade", "head")
    assert fingerprint(owner_conn_dsn) == before


def test_the_warehouse_data_survives_the_round_trip(warehouse, owner_conn_dsn) -> None:
    with psycopg.connect(owner_conn_dsn) as conn:
        orders = conn.execute("SELECT count(*) FROM core.fact_orders").fetchone()[0]
    alembic("downgrade", "-1")
    alembic("upgrade", "head")
    with psycopg.connect(owner_conn_dsn) as conn:
        assert conn.execute("SELECT count(*) FROM core.fact_orders").fetchone()[0] == orders
