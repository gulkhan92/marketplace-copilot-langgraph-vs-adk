"""Framework Lab: stored benchmark runs, failure examples and small runs started by an admin."""

from __future__ import annotations

import uuid
from datetime import datetime
from pathlib import Path
from typing import Annotated, Any, Literal

import httpx
from agent_core.bakeoff import GOLDEN
from agent_core.config import AgentSettings
from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from ..config import Settings
from ..deps import (
    Principal,
    client_ip,
    get_scoped_db,
    get_settings_dep,
    require_permission,
    require_role,
)
from ..errors import ProblemError, problem_responses
from ..lab.jobs import JobRegistry
from ..security.permissions import Permission, Role
from ..services import audit

router = APIRouter(prefix="/lab", tags=["framework lab"])
Lab = Annotated[Principal, Depends(require_permission(Permission.LAB_USE))]
Admin = Annotated[Principal, Depends(require_role(Role.ADMIN))]
Session = Annotated[AsyncSession, Depends(get_scoped_db)]
COMMON = problem_responses(401, 403, 404)
CHECKS = ("route_ok", "refusal_ok", "answer_fact_ok", "probe_ok")
MAX_LATENCIES = 2000


class RunRow(BaseModel):
    benchmark_run_id: uuid.UUID
    framework: str
    mode: str
    model: str
    split: str
    temperature: float
    started_at: datetime
    finished_at: datetime | None
    results: int
    failed: int
    route_accuracy: float | None
    p50_ms: float | None


class RunList(BaseModel):
    model_config = ConfigDict(json_schema_extra={"examples": [{"runs": []}]})
    runs: list[RunRow]


class CategoryRow(BaseModel):
    category: str
    n: int
    route_ok: float | None
    answer_fact_ok: float | None
    probe_ok: float | None
    failed: float


class RunDetail(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "run": None,
                    "categories": [],
                    "latency_ms": [820.5, 1210.0],
                    "p50_ms": 1015.2,
                    "p95_ms": 1210.0,
                    "tokens": {"in": 5200, "out": 900},
                }
            ]
        }
    )
    run: RunRow
    categories: list[CategoryRow]
    latency_ms: list[float]
    p50_ms: float | None
    p95_ms: float | None
    tokens: dict[str, int]


class Failure(BaseModel):
    result_id: int
    question_id: str
    category: str | None
    language: str | None
    repetition: int
    failed_checks: list[str]
    error: str | None
    scores: dict[str, Any]
    metrics: dict[str, Any]
    question: str | None = None
    expected: dict[str, Any] | None = None
    trace: list[dict[str, Any]] | None = None


class FailureList(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={"examples": [{"total": 0, "golden_available": False, "failures": []}]}
    )
    total: int
    golden_available: bool
    failures: list[Failure]


class LabStatus(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "golden_available": False,
                    "llm_reachable": False,
                    "running_job": None,
                    "docs": "docs/COMPARISON.md",
                }
            ]
        }
    )
    golden_available: bool
    golden_path: str
    llm_reachable: bool
    running_job: dict[str, Any] | None
    docs: str


class StartRun(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "examples": [
                {"split": "dev", "limit": 10, "frameworks": ["langgraph", "adk"], "repetitions": 1}
            ]
        },
    )
    split: Literal["dev", "test"] = "dev"
    limit: int = Field(default=10, ge=1, le=50)
    frameworks: list[Literal["langgraph", "adk"]] = Field(
        default=["langgraph", "adk"], min_length=1, max_length=2
    )
    repetitions: int = Field(default=1, ge=1, le=3)


class JobOut(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "job_id": "a1b2",
                    "status": "running",
                    "split": "dev",
                    "limit": 10,
                    "frameworks": ["adk"],
                    "repetitions": 1,
                    "started_at": "2026-12-14T10:00:00+00:00",
                    "finished_at": None,
                    "exit_code": None,
                    "output": [],
                }
            ]
        }
    )
    job_id: str
    status: str
    split: str
    limit: int
    frameworks: list[str]
    repetitions: int
    started_at: str
    finished_at: str | None
    exit_code: int | None
    output: list[str]


def get_jobs(request: Request) -> JobRegistry:
    jobs: JobRegistry = request.app.state.bench_jobs
    return jobs


def golden_items() -> dict[str, dict[str, Any]]:
    path = Path(GOLDEN)
    if not path.exists():
        return {}
    import json

    items: dict[str, dict[str, Any]] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            item = json.loads(line)
            items[item["id"]] = item
    return items


async def llm_reachable() -> bool:
    base = AgentSettings().llm_base_url.rstrip("/")
    try:
        async with httpx.AsyncClient(timeout=2.0) as client:
            return (await client.get(f"{base}/models")).status_code < 400
    except httpx.HTTPError:
        return False


RUN_SQL = (
    "SELECT r.benchmark_run_id, r.framework, r.mode, r.model, r.split, r.temperature, r.started_at, "
    "r.finished_at, count(x.result_id) AS results, "
    "count(*) FILTER (WHERE (x.scores->>'failed')::boolean) AS failed, "
    "avg((x.scores->>'route_ok')::boolean::int) AS route_accuracy, "
    "percentile_cont(0.5) WITHIN GROUP (ORDER BY (x.metrics->>'latency_ms')::float) AS p50_ms "
    "FROM app.benchmark_runs r LEFT JOIN app.benchmark_results x USING (benchmark_run_id) "
)


def _row(r: Any) -> RunRow:
    return RunRow(
        benchmark_run_id=r["benchmark_run_id"],
        framework=r["framework"],
        mode=r["mode"],
        model=r["model"],
        split=r["split"],
        temperature=r["temperature"],
        started_at=r["started_at"],
        finished_at=r["finished_at"],
        results=int(r["results"] or 0),
        failed=int(r["failed"] or 0),
        route_accuracy=None
        if r["route_accuracy"] is None
        else round(float(r["route_accuracy"]), 4),
        p50_ms=None if r["p50_ms"] is None else round(float(r["p50_ms"]), 1),
    )


@router.get(
    "/status", response_model=LabStatus, summary="What the lab can do now", responses=COMMON
)
async def status(_: Lab, jobs: JobRegistry = Depends(get_jobs)) -> LabStatus:
    """Whether the golden question set exists and the model server answers, and the running job."""
    running = jobs.running()
    return LabStatus(
        golden_available=Path(GOLDEN).exists(),
        golden_path=str(Path(GOLDEN).relative_to(Path(GOLDEN).parents[2]))
        if Path(GOLDEN).exists()
        else "data/eval/golden_questions.jsonl",
        llm_reachable=await llm_reachable(),
        running_job=running.public() if running else None,
        docs="docs/COMPARISON.md",
    )


@router.get("/runs", response_model=RunList, summary="Stored benchmark runs", responses=COMMON)
async def runs(
    _: Lab,
    session: Session,
    framework: Annotated[Literal["langgraph", "adk"] | None, Query()] = None,
    mode: Annotated[Literal["A", "B"] | None, Query()] = None,
    split: Annotated[Literal["dev", "test"] | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> RunList:
    """Newest first, with the number of results, failures, route accuracy and median latency."""
    rows = (
        (
            await session.execute(
                text(
                    RUN_SQL + "WHERE (CAST(:fw AS text) IS NULL OR r.framework = :fw) "
                    "AND (CAST(:mode AS text) IS NULL OR r.mode = :mode) "
                    "AND (CAST(:split AS text) IS NULL OR r.split = :split) "
                    "GROUP BY r.benchmark_run_id ORDER BY r.started_at DESC LIMIT :limit"
                ),
                {"fw": framework, "mode": mode, "split": split, "limit": limit},
            )
        )
        .mappings()
        .all()
    )
    return RunList(runs=[_row(r) for r in rows])


async def _run_or_404(session: AsyncSession, run_id: uuid.UUID) -> RunRow:
    row = (
        (
            await session.execute(
                text(RUN_SQL + "WHERE r.benchmark_run_id = :id GROUP BY r.benchmark_run_id"),
                {"id": run_id},
            )
        )
        .mappings()
        .first()
    )
    if row is None:
        raise ProblemError(404, "run-not-found", "Benchmark run not found")
    return _row(row)


@router.get(
    "/runs/{run_id}",
    response_model=RunDetail,
    summary="One run: accuracy by category and latency",
    responses=COMMON,
)
async def run_detail(run_id: uuid.UUID, _: Lab, session: Session) -> RunDetail:
    run = await _run_or_404(session, run_id)
    cats = (
        (
            await session.execute(
                text(
                    "SELECT scores->>'category' AS category, count(*) AS n, "
                    "avg((scores->>'route_ok')::boolean::int) AS route_ok, "
                    "avg((scores->>'answer_fact_ok')::boolean::int) AS answer_fact_ok, "
                    "avg((scores->>'probe_ok')::boolean::int) AS probe_ok, "
                    "avg((scores->>'failed')::boolean::int) AS failed "
                    "FROM app.benchmark_results WHERE benchmark_run_id = :id GROUP BY 1 ORDER BY 1"
                ),
                {"id": run_id},
            )
        )
        .mappings()
        .all()
    )
    lat = [
        float(v)
        for v in (
            await session.execute(
                text(
                    "SELECT (metrics->>'latency_ms')::float FROM app.benchmark_results "
                    "WHERE benchmark_run_id = :id AND metrics->>'latency_ms' IS NOT NULL "
                    "ORDER BY 1 LIMIT :n"
                ),
                {"id": run_id, "n": MAX_LATENCIES},
            )
        )
        .scalars()
        .all()
    ]
    tok = (
        (
            await session.execute(
                text(
                    "SELECT coalesce(sum((metrics->>'tokens_in')::float), 0) AS tin, "
                    "coalesce(sum((metrics->>'tokens_out')::float), 0) AS tout "
                    "FROM app.benchmark_results WHERE benchmark_run_id = :id"
                ),
                {"id": run_id},
            )
        )
        .mappings()
        .one()
    )

    def pct(q: float) -> float | None:
        return round(lat[min(len(lat) - 1, int(q * len(lat)))], 1) if lat else None

    rate = lambda v: None if v is None else round(float(v), 4)  # noqa: E731
    return RunDetail(
        run=run,
        categories=[
            CategoryRow(
                category=c["category"] or "unknown",
                n=int(c["n"]),
                route_ok=rate(c["route_ok"]),
                answer_fact_ok=rate(c["answer_fact_ok"]),
                probe_ok=rate(c["probe_ok"]),
                failed=round(float(c["failed"] or 0), 4),
            )
            for c in cats
        ],
        latency_ms=[round(v, 1) for v in lat],
        p50_ms=pct(0.5),
        p95_ms=pct(0.95),
        tokens={"in": int(tok["tin"]), "out": int(tok["tout"])},
    )


@router.get(
    "/runs/{run_id}/failures",
    response_model=FailureList,
    summary="Failure examples of a run",
    responses=COMMON,
)
async def failures(
    run_id: uuid.UUID,
    _: Lab,
    session: Session,
    category: Annotated[str | None, Query(max_length=60)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0, le=10_000)] = 0,
) -> FailureList:
    """Results that failed or missed a check. The question and the expected values come from the
    golden set when that file exists; the trace is the stored normalized trace."""
    await _run_or_404(session, run_id)
    where = (
        "benchmark_run_id = :id AND ((scores->>'failed')::boolean OR "
        + " OR ".join(f"(scores->>'{c}') = 'false'" for c in CHECKS)
        + ") AND (CAST(:cat AS text) IS NULL OR scores->>'category' = :cat)"
    )
    total = (
        await session.execute(
            text(f"SELECT count(*) FROM app.benchmark_results WHERE {where}"),
            {"id": run_id, "cat": category},
        )
    ).scalar_one()
    rows = (
        (
            await session.execute(
                text(
                    "SELECT result_id, question_id, repetition, scores, metrics, trace "
                    f"FROM app.benchmark_results WHERE {where} ORDER BY result_id LIMIT :limit OFFSET :offset"
                ),
                {"id": run_id, "cat": category, "limit": limit, "offset": offset},
            )
        )
        .mappings()
        .all()
    )
    golden = golden_items()
    out = []
    for r in rows:
        scores = dict(r["scores"])
        item = golden.get(r["question_id"])
        out.append(
            Failure(
                result_id=r["result_id"],
                question_id=r["question_id"],
                category=scores.get("category"),
                language=scores.get("language"),
                repetition=r["repetition"],
                failed_checks=[c for c in CHECKS if scores.get(c) is False]
                + (["run_failed"] if scores.get("failed") else []),
                error=scores.get("error"),
                scores=scores,
                metrics=dict(r["metrics"]),
                question=item.get("question") if item else None,
                expected={
                    k: item.get(k)
                    for k in (
                        "expected_route",
                        "expected_facts",
                        "expected_slots",
                        "expected_terms",
                    )
                    if item and item.get(k) is not None
                }
                if item
                else None,
                trace=r["trace"],
            )
        )
    return FailureList(total=int(total), golden_available=bool(golden), failures=out)


@router.post(
    "/runs",
    response_model=JobOut,
    status_code=202,
    summary="Start a small benchmark run (admin)",
    responses=problem_responses(401, 403, 409, 422, 503),
)
async def start_run(
    body: StartRun,
    request: Request,
    principal: Admin,
    session: Session,
    jobs: JobRegistry = Depends(get_jobs),
    settings: Settings = Depends(get_settings_dep),
) -> JobOut:
    """Runs the first `limit` questions of a split once per framework as a background job. It
    refuses to start without the golden set or the model server, and while another job runs."""
    if not Path(GOLDEN).exists():
        raise ProblemError(
            409,
            "golden-set-missing",
            "Golden set not found",
            "data/eval/golden_questions.jsonl does not exist, so there are no questions to run.",
        )
    if jobs.running() is not None:
        raise ProblemError(
            409,
            "benchmark-running",
            "A run is already in progress",
            "Wait for it to finish: the model server is shared.",
        )
    if not await llm_reachable():
        raise ProblemError(
            503,
            "llm-unavailable",
            "Model server unavailable",
            "Start the model server first (make llm-up).",
        )
    job = jobs.new_job(
        split=body.split,
        limit=body.limit,
        frameworks=list(body.frameworks),
        repetitions=body.repetitions,
        started_by=str(principal.user_id),
    )
    await audit.record(
        session,
        settings,
        audit.BENCHMARK_START,
        actor_id=principal.user_id,
        resource=f"benchmark:{job.job_id}",
        detail={
            "split": body.split,
            "limit": body.limit,
            "frameworks": body.frameworks,
            "repetitions": body.repetitions,
        },
        ip=client_ip(request),
    )
    jobs.start(job)
    return JobOut(**job.public())


@router.get(
    "/jobs/{job_id}", response_model=JobOut, summary="Progress of a started run", responses=COMMON
)
async def job(job_id: str, _: Lab, jobs: JobRegistry = Depends(get_jobs)) -> JobOut:
    found = jobs.jobs.get(job_id)
    if found is None:
        raise ProblemError(404, "job-not-found", "Job not found")
    return JobOut(**found.public())
