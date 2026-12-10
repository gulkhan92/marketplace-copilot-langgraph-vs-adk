"""Measures endpoint latency against the performance database (see seed_perf.py).

The response cache is disabled so every request runs its queries. Requests go through the
full ASGI stack (authentication, scope, queries, serialization) without a network hop.

Usage (from apps/api): POSTGRES_DB=marketplace_perf python -m perf.bench [--runs 30]
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import platform
import statistics
import struct
import sys
import time
from pathlib import Path

import httpx
import psycopg

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT / "data" / "scripts"), str(ROOT / "packages" / "agent_core" / "src")]

from marketplace_api import seed  # noqa: E402
from marketplace_api.analytics.reviews import EmbeddingService  # noqa: E402
from marketplace_api.config import Settings  # noqa: E402
from marketplace_api.main import create_app  # noqa: E402

PASSWORD = "perf-benchmark-password-1"
AGGREGATE_BUDGET_MS = 300
SEARCH_BUDGET_MS = 400
A = "/api/v1/analytics"
R = "/api/v1/reviews"

VARIANTS: list[dict[str, str]] = [
    {},
    {"state": "SP"},
    {"date_from": "2017-06-01", "date_to": "2018-06-30"},
    {"category": "category_3", "compare": "previous_year"},
]
ENDPOINTS: list[tuple[str, str, dict[str, str]]] = [
    ("aggregate", f"{A}/kpis", {}),
    ("aggregate", f"{A}/revenue/timeseries", {"grain": "week", "compare": "previous_year"}),
    ("aggregate", f"{A}/revenue/by-category", {}),
    ("aggregate", f"{A}/revenue/by-state", {}),
    ("aggregate", f"{A}/revenue/by-payment", {}),
    ("aggregate", f"{A}/revenue/installments", {}),
    ("aggregate", f"{A}/orders/funnel", {}),
    ("aggregate", f"{A}/orders/heatmap", {}),
    ("aggregate", f"{A}/customers/cohorts", {}),
    ("aggregate", f"{A}/customers/new-vs-repeat", {}),
    ("aggregate", f"{A}/delivery/summary", {}),
    ("aggregate", f"{A}/delivery/distribution", {}),
    ("aggregate", f"{A}/delivery/by-state", {}),
    ("aggregate", f"{A}/sellers/top", {}),
    ("aggregate", f"{A}/sellers/pareto", {}),
    ("aggregate", f"{A}/forecast", {}),
    ("aggregate", f"{R}/topics", {}),
    ("aggregate", f"{R}/sentiment-trend", {}),
    ("aggregate", "/api/v1/meta/filters", {}),
    ("search", f"{R}/search", {"q": "entrega atrasou", "mode": "keyword"}),
    ("search", f"{R}/search", {"q": "produto de qualidade", "mode": "hybrid"}),
    ("search", f"{R}/search", {"q": "produto de qualidade", "mode": "semantic", "state": "SP"}),
]


class BenchProvider:
    dimension = 1024

    def embed(self, texts: list[str]) -> list[list[float]]:
        out = []
        for text in texts:
            seed_words = struct.unpack("<8I", hashlib.sha256(text.encode()).digest())
            vec = [((seed_words[i % 8] >> (i % 24)) & 0xFF) / 255.0 - 0.5 for i in range(1024)]
            norm = sum(x * x for x in vec) ** 0.5
            out.append([x / norm for x in vec])
        return out


def percentile(values: list[float], pct: float) -> float:
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, round(pct / 100 * len(ordered) + 0.5) - 1))
    return ordered[index]


async def login(client: httpx.AsyncClient, email: str) -> dict[str, str]:
    response = await client.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})
    response.raise_for_status()
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


async def measure(
    client: httpx.AsyncClient, headers: dict[str, str], path: str, base: dict[str, str], runs: int
) -> list[float]:
    samples: list[float] = []
    for i in range(runs + 2):
        params = {**base, **VARIANTS[i % len(VARIANTS)]} if "search" not in path else dict(base)
        if "search" in path and i % 2:
            params["state"] = "SP"
        started = time.perf_counter()
        response = await client.get(path, headers=headers, params=params)
        elapsed = (time.perf_counter() - started) * 1000
        if response.status_code not in (200, 409, 422):
            raise RuntimeError(f"{path} {params} -> {response.status_code} {response.text[:200]}")
        if i >= 2 and response.status_code == 200:
            samples.append(elapsed)
    return samples


async def run(runs: int) -> list[dict[str, object]]:
    settings = Settings(
        app_env="test",
        cookie_secure=False,
        analytics_cache_ttl_seconds=0,
        login_rate_limit="100000/minute",
        search_embeddings="off",
        jwt_secret="perf-secret-perf-secret-perf-secret-0000",
        audit_hash_key="perf-audit-key-perf-audit-key-0000000",
    )
    with psycopg.connect(settings_owner_dsn(settings)) as conn:
        seed.seed(
            conn,
            {
                k: PASSWORD
                for k in (
                    "DEMO_ADMIN_PASSWORD",
                    "DEMO_ANALYST_PASSWORD",
                    "DEMO_SELLER_PASSWORD",
                    "DEMO_VIEWER_PASSWORD",
                )
            },
        )
    app = create_app(settings)
    app.state.embedder = EmbeddingService("bench", 8, True, provider=BenchProvider())
    results: list[dict[str, object]] = []
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app, client=("203.0.113.9", 1)), base_url="http://perf"
    ) as client:
        scopes = {
            "analyst": await login(client, "analyst@example.com"),
            "seller": await login(client, "seller@example.com"),
        }
        for scope, headers in scopes.items():
            for kind, path, base in ENDPOINTS:
                samples = await measure(client, headers, path, base, runs)
                if not samples:
                    continue
                results.append(
                    {
                        "scope": scope,
                        "kind": kind,
                        "endpoint": path.removeprefix("/api/v1"),
                        "runs": len(samples),
                        "p50_ms": round(statistics.median(samples), 1),
                        "p95_ms": round(percentile(samples, 95), 1),
                        "max_ms": round(max(samples), 1),
                    }
                )
                print(
                    f"{scope:8} {path:45} p50={results[-1]['p50_ms']:7} p95={results[-1]['p95_ms']:7}",
                    flush=True,
                )
    await app.state.db.dispose()
    return results


def settings_owner_dsn(settings: Settings) -> str:
    return (
        f"postgresql://app_owner:{settings.app_owner_password}"
        f"@{settings.postgres_host}:{settings.postgres_port}/{settings.postgres_db}"
    )


def render(results: list[dict[str, object]], runs: int) -> str:
    def budget(row: dict[str, object]) -> int:
        return SEARCH_BUDGET_MS if row["kind"] == "search" else AGGREGATE_BUDGET_MS

    lines = [
        "| Scope | Endpoint | p50 (ms) | p95 (ms) | Max (ms) | Budget (ms) | Result |",
        "|---|---|---|---|---|---|---|",
    ]
    for r in results:
        ok = "met" if float(r["p95_ms"]) <= budget(r) else "MISSED"  # type: ignore[arg-type]
        lines.append(
            f"| {r['scope']} | `{r['endpoint']}` | {r['p50_ms']} | {r['p95_ms']} | {r['max_ms']} | {budget(r)} | {ok} |"
        )
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--runs", type=int, default=30)
    args = parser.parse_args()
    results = asyncio.run(run(args.runs))
    table = render(results, args.runs)
    meta = {
        "machine": platform.platform(),
        "python": platform.python_version(),
        "runs": args.runs,
        "recorded": time.strftime("%Y-%m-%d"),
    }
    out = ROOT / "data" / "processed" / "perf_results.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"meta": meta, "results": results}, indent=2), encoding="utf-8")
    print(table)
    missed = [r for r in results if "MISSED" in render([r], args.runs)]
    sys.exit(1 if missed else 0)


if __name__ == "__main__":
    main()
