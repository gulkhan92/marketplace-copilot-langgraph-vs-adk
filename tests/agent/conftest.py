"""Fixtures for agent tests. They use the migrated test warehouse of the `warehouse` fixture."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import psycopg
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "packages" / "agent_core" / "src"))

from _common import connect  # noqa: E402
from agent_core.config import AgentSettings  # noqa: E402
from agent_core.schemas import RunContext  # noqa: E402
from agent_core.semantic import SemanticLayer  # noqa: E402
from agent_core.tools import ToolEnv  # noqa: E402
from build_eval_sets import Builder  # noqa: E402


@pytest.fixture(scope="session")
def settings() -> AgentSettings:
    return AgentSettings(
        postgres_host=os.environ.get("TEST_POSTGRES_HOST", "localhost"),
        postgres_port=int(os.environ.get("TEST_POSTGRES_PORT", "5434")),
        postgres_db=os.environ.get("TEST_POSTGRES_DB", "marketplace_test"),
    )


@pytest.fixture(scope="session")
def env(warehouse, settings: AgentSettings) -> ToolEnv:
    return ToolEnv(settings=settings, layer=SemanticLayer.load())


@pytest.fixture(scope="session")
def owner_conn_dsn(warehouse) -> str:
    from _common import Settings

    s = Settings()
    return s.owner_dsn()


@pytest.fixture(scope="session")
def sellers(owner_conn_dsn: str) -> dict[str, str]:
    with psycopg.connect(owner_conn_dsn) as conn:
        rows = conn.execute(
            "SELECT seller_id FROM core.fact_order_items GROUP BY seller_id ORDER BY sum(price) DESC"
        ).fetchall()
    return {"own": rows[0][0], "other": rows[1][0]}


@pytest.fixture
def analyst() -> RunContext:
    return RunContext(role="analyst")


@pytest.fixture
def seller_ctx(sellers: dict[str, str]) -> RunContext:
    return RunContext(role="seller", seller_id=sellers["own"])


@pytest.fixture
def enrichment(owner_conn_dsn: str):
    """Sentiment and two topics for every review chunk, removed afterwards."""
    with psycopg.connect(owner_conn_dsn) as conn:
        conn.execute(
            "INSERT INTO rag.review_topics (topic_id, keywords, label_en, size) VALUES "
            "(1, ARRAY['entrega','prazo'], 'delivery delay', 0), (2, ARRAY['qualidade'], 'praise', 0)"
        )
        conn.execute(
            "INSERT INTO rag.review_sentiment (chunk_id, label, score, model) "
            "SELECT chunk_id, CASE WHEN score >= 4 THEN 'positive' WHEN score = 3 THEN 'neutral' "
            "ELSE 'negative' END, 0.9, 'test' FROM rag.review_chunks"
        )
        conn.execute(
            "INSERT INTO rag.review_topic_assignments (chunk_id, topic_id) "
            "SELECT chunk_id, CASE WHEN score <= 2 THEN 1 ELSE 2 END FROM rag.review_chunks"
        )
        conn.commit()
    yield
    with psycopg.connect(owner_conn_dsn) as conn:
        conn.execute("DELETE FROM rag.review_topic_assignments")
        conn.execute("DELETE FROM rag.review_sentiment")
        conn.execute("DELETE FROM rag.review_topics")
        conn.commit()


@pytest.fixture(scope="session")
def golden(warehouse) -> list[dict]:
    """Golden items computed from the synthetic warehouse with the real builder."""
    with connect() as conn:
        b = Builder(conn)
        b.fill(8, b.single_metric)
        b.fill(8, b.filtered)
        b.fill(4, b.comparison)
        b.fill(4, b.review_insight)
        b.fill(3, b.forecast)
        b.fill(3, lambda: b.single_metric("pt", "portuguese"))
        b.from_list("ambiguous", ["How are things going?", "Show me the trend."], "clarify", 2)
        b.from_list("out_of_scope", ["Recommend a good restaurant near the office."], "refuse", 1)
        items = b.items
    for n, item in enumerate(items, 1):
        item["id"] = f"gq-{n:03d}"
    return items
