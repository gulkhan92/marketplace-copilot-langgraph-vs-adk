"""Stores benchmark runs in `app.benchmark_runs` and `app.benchmark_results`, and writes the JSON
exports. Rows are written as the schema owner, because the benchmark is a maintenance job and the
API roles have no reason to write these tables."""

from __future__ import annotations

import json
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote

import psycopg
from agent_core.config import REPO_ROOT
from psycopg.types.json import Jsonb

BENCH_DIR = REPO_ROOT / "docs" / "benchmarks"


def owner_dsn() -> str:
    env = os.environ
    return (
        f"postgresql://app_owner:{quote(env.get('APP_OWNER_PASSWORD', ''), safe='')}"
        f"@{env.get('POSTGRES_HOST', 'localhost')}:{env.get('POSTGRES_PORT', '5433')}"
        f"/{env.get('POSTGRES_DB', 'marketplace')}"
    )


def store_cell(
    conn: psycopg.Connection[Any],
    *,
    framework: str,
    mode: str,
    model: str,
    split: str,
    temperature: float,
    config: dict[str, Any],
    rows: list[dict[str, Any]],
    started_at: datetime,
) -> str:
    """One benchmark run (a cell) with one result row per question and repetition."""
    run_id = conn.execute(
        "INSERT INTO app.benchmark_runs (framework, mode, model, split, temperature, config, "
        "started_at, finished_at) VALUES (%s, %s, %s, %s, %s, %s, %s, now()) "
        "RETURNING benchmark_run_id",
        (framework, mode, model, split, temperature, Jsonb(config), started_at),
    ).fetchone()[0]
    for row in rows:
        scores = {k: v for k, v in row.items() if k not in ("trace", "step_ms", "answer_digest")}
        metrics = {
            "latency_ms": row.get("latency_ms"),
            "first_event_ms": row.get("first_event_ms"),
            "tokens_in": row.get("tokens_in"),
            "tokens_out": row.get("tokens_out"),
            "steps": row.get("steps"),
            "llm_calls": row.get("llm_calls"),
            "step_ms": row.get("step_ms"),
        }
        conn.execute(
            "INSERT INTO app.benchmark_results (benchmark_run_id, question_id, repetition, "
            "scores, metrics, trace) VALUES (%s, %s, %s, %s, %s, %s)",
            (
                run_id,
                row["item_id"],
                row["repetition"],
                Jsonb(scores),
                Jsonb(metrics),
                Jsonb(row["trace"]) if row.get("trace") else None,
            ),
        )
    conn.commit()
    return str(run_id)


def write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, indent=2, sort_keys=True, default=str) + "\n", encoding="utf-8"
    )


def read_json(path: Path) -> Any | None:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def now() -> datetime:
    return datetime.now(UTC)
