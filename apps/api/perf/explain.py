"""EXPLAIN checks for the queries that dominate latency. Prints the access paths used so a
regression (a lost index, a sequential scan on a large table) is visible.

Usage (from apps/api): POSTGRES_DB=marketplace_perf python -m perf.explain
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import psycopg

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT / "data" / "scripts")]

from _common import Settings  # noqa: E402

VECTOR = "[" + ",".join(["0.01"] * 1024) + "]"

CHECKS: list[tuple[str, str, str, tuple[str, ...]]] = [
    (
        "keyword search uses the full text index for selective terms",
        "app_user",
        "SELECT chunk_id FROM rag.review_chunks c WHERE c.tsv @@ to_tsquery('portuguese', 'embalagem & danificada & atrasou & muito & produto') "
        "AND c.state = 'AC'",
        ("ix_chunks_tsv", "ix_chunks_state"),
    ),
    (
        "semantic search uses the HNSW index",
        "app_user",
        f"SELECT chunk_id FROM rag.review_chunks c WHERE c.embedding IS NOT NULL "
        f"ORDER BY c.embedding <=> CAST('{VECTOR}' AS vector) LIMIT 100",
        ("ix_chunks_embedding",),
    ),
    (
        "unscoped orders view reads a materialized view with its date index",
        "app_full",
        "SELECT sum(gmv) FROM analytics_full.orders_enriched WHERE purchase_date = '2018-01-15'",
        ("orders_enriched_purchase_date_idx",),
    ),
    (
        "seller scope reaches the order items through the seller index",
        "app_user",
        "SELECT sum(price) FROM core.fact_order_items WHERE seller_id = 's0004'",
        ("ix_fact_items_seller",),
    ),
]


def plan_text(conn: psycopg.Connection, sql: str) -> str:
    row = conn.execute(f"EXPLAIN (FORMAT JSON) {sql}").fetchone()  # type: ignore[arg-type]
    return json.dumps(row[0] if row else "")


def main() -> int:
    settings = Settings()
    passwords = {
        "app_user": settings.app_user_password,
        "app_full": settings.app_full_password,
    }
    failed = 0
    for label, role, sql, expected in CHECKS:
        dsn = (
            f"postgresql://{role}:{passwords[role]}@{settings.postgres_host}:"
            f"{settings.postgres_port}/{settings.postgres_db}"
        )
        with psycopg.connect(dsn) as conn:
            conn.execute("SELECT set_config('app.role', 'analyst', true)")
            text = plan_text(conn, sql)
        ok = any(token in text for token in expected)
        failed += not ok
        print(f"{'ok  ' if ok else 'FAIL'} {label}")
        if not ok:
            print(f"     expected plan to mention {expected}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
