"""Builds a warehouse of realistic volume from synthetic data, for performance measurements.

The data is synthetic (see tests/fixtures/make_synthetic_olist.py) and sized like the public
Olist dataset. It is not the real dataset, so results show how the system scales, not how the
real data behaves.

Usage: POSTGRES_DB=marketplace_perf python -m perf.seed_perf  (run from apps/api)
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

import psycopg

ROOT = Path(__file__).resolve().parents[3]
API = ROOT / "apps" / "api"
sys.path[:0] = [str(ROOT / "data" / "scripts"), str(ROOT / "tests" / "fixtures"), str(API)]

STATES = [
    "SP",
    "RJ",
    "MG",
    "RS",
    "PR",
    "SC",
    "BA",
    "DF",
    "GO",
    "ES",
    "PE",
    "CE",
    "PA",
    "MT",
    "MA",
    "MS",
    "PB",
    "RN",
    "PI",
    "AL",
    "SE",
    "TO",
    "RO",
    "AM",
    "AC",
    "AP",
    "RR",
]
SCALE = {
    "n_orders": 99_000,
    "n_sellers": 3_000,
    "n_customers": 96_000,
    "n_products": 33_000,
    "extra_categories": 68,
}

ENRICHMENT = [
    # Random but fixed-seed style vectors are enough: only the cost of the index scan matters.
    "SELECT setseed(0.42)",
    # The reference to chunk_id makes the subquery correlated, so every row gets its own vector.
    "UPDATE rag.review_chunks c SET embedding = CAST('[' || array_to_string(ARRAY("
    "SELECT random() - 0.5 + 0 * c.chunk_id FROM generate_series(1, 1024)), ',') || ']' AS vector)",
    "INSERT INTO rag.review_sentiment (chunk_id, label, score, model) "
    "SELECT chunk_id, CASE WHEN score >= 4 THEN 'positive' WHEN score = 3 THEN 'neutral' "
    "ELSE 'negative' END, 0.9, 'perf' FROM rag.review_chunks",
    "INSERT INTO rag.review_topics (topic_id, keywords, label_en, size) "
    "SELECT g, ARRAY['palavra' || g], 'topic ' || g, 0 FROM generate_series(1, 20) g",
    "INSERT INTO rag.review_topic_assignments (chunk_id, topic_id) "
    "SELECT chunk_id, 1 + (chunk_id % 20) FROM rag.review_chunks",
    "CREATE INDEX IF NOT EXISTS ix_chunks_tsv ON rag.review_chunks USING gin (tsv)",
    "CREATE INDEX IF NOT EXISTS ix_chunks_embedding ON rag.review_chunks "
    "USING hnsw (embedding vector_cosine_ops) WITH (m = 16, ef_construction = 64)",
]


def step(label: str) -> float:
    print(f"[{time.strftime('%H:%M:%S')}] {label}", flush=True)
    return time.perf_counter()


def main() -> None:
    from _common import Settings
    from make_synthetic_olist import generate

    database = os.environ.get("POSTGRES_DB", "marketplace_perf")
    os.environ["POSTGRES_DB"] = database
    settings = Settings()
    target = ROOT / "data" / "processed" / "perf_synthetic"
    if not (target / "olist_orders_dataset.csv").exists():
        step("Generating synthetic data")
        generate(target, states=STATES, **SCALE)
    step("Migrating")
    subprocess.run(
        [sys.executable, "-m", "alembic", "downgrade", "base"],
        cwd=API,
        check=False,
        capture_output=True,
    )
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=API, check=True)
    step("Loading warehouse")
    import load_warehouse

    load_warehouse.load(target)
    dsn = settings.owner_dsn()
    with psycopg.connect(dsn, autocommit=True) as conn:
        for statement in ENRICHMENT:
            started = step(statement[:70])
            conn.execute(statement)  # type: ignore[arg-type]
            print(f"    {time.perf_counter() - started:.1f}s", flush=True)
        conn.execute("ANALYZE")
        counts = conn.execute(
            "SELECT (SELECT count(*) FROM core.fact_orders), (SELECT count(*) FROM core.fact_order_items),"
            " (SELECT count(*) FROM rag.review_chunks)"
        ).fetchone()
    print(f"Ready: {counts[0]:,} orders, {counts[1]:,} items, {counts[2]:,} review chunks")


if __name__ == "__main__":
    main()
