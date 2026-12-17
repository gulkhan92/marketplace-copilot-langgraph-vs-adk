"""Runs golden questions through a framework adapter and collects scored runs.

The harness drives the same entry point the Copilot API uses (`astream`), times it from the
outside, scores the normalized result, and never looks inside a framework. One model server means
every run is sequential."""

from __future__ import annotations

import asyncio
import time
import uuid
from collections.abc import Callable
from contextlib import AsyncExitStack
from dataclasses import dataclass, field
from typing import Any

from agent_core.bakeoff import contexts_for
from agent_core.pipeline import AgentPipeline, RunResult
from agent_core.schemas import RunContext

from .faults import FaultState, FaultyEnv, FaultyLLM, classify
from .scoring import score_run

RUN_TIMEOUT_SECONDS = 300.0
FRAMEWORKS = ("langgraph", "adk")
LOW_TEMPERATURE = 0.3


class ConfiguredLLM:
    """Applies the temperature, the seed and the thinking mode of a benchmark cell to every model
    call of the shared pipeline, whichever framework makes it."""

    def __init__(
        self, inner: Any, temperature: float, seed: int | None, thinking: bool | None
    ) -> None:
        self.inner = inner
        self.model = getattr(inner, "model", "unknown")
        self.temperature = temperature
        self.seed = seed
        self.thinking = thinking

    def chat(self, messages: list[dict[str, Any]], **kwargs: Any) -> Any:
        kwargs.setdefault("temperature", self.temperature)
        if self.seed is not None:
            kwargs["seed"] = self.seed
        if self.thinking is not None and kwargs.get("thinking") is None:
            kwargs["thinking"] = self.thinking
        return self.inner.chat(messages, **kwargs)


PipelineFactory = Callable[[Any], AgentPipeline]


@dataclass
class Cell:
    framework: str
    mode: str
    temperature: float

    @property
    def label(self) -> str:
        return f"{self.framework}-{self.mode}-t{self.temperature:g}"


@dataclass
class BenchConfig:
    frameworks: tuple[str, ...] = FRAMEWORKS
    modes: tuple[str, ...] = ("A",)
    temperatures: tuple[float, ...] = (0.0, LOW_TEMPERATURE)
    repetitions: int = 3
    warmup: bool = True
    split: str = "test"
    limit: int = 0
    seed: int = 20240601
    thinking: bool | None = None
    persistence: str = "memory"  # "memory" or "postgres"
    run_timeout: float = RUN_TIMEOUT_SECONDS
    kind: str = "measured"  # "measured" or "stub"
    extra: dict[str, Any] = field(default_factory=dict)

    def cells(self) -> list[Cell]:
        return [
            Cell(f, m, t) for f in self.frameworks for m in self.modes for t in self.temperatures
        ]


async def build_copilot(
    framework: str,
    pipeline: AgentPipeline,
    stack: AsyncExitStack,
    persistence: str = "memory",
    settings: Any = None,
) -> Any:
    """The adapter of one framework over the shared pipeline, with in memory or Postgres state."""
    if framework == "langgraph":
        from agents_langgraph import LangGraphCopilot

        if persistence == "postgres":
            from agents_langgraph.checkpoint import open_checkpointer

            saver = await stack.enter_async_context(open_checkpointer(settings))
        else:
            from langgraph.checkpoint.memory import InMemorySaver

            saver = InMemorySaver()
        return LangGraphCopilot(pipeline, checkpointer=saver)
    if framework == "adk":
        from agents_adk import AdkCopilot

        service = None
        if persistence == "postgres":
            from agents_adk.session import make_session_service

            service = make_session_service(settings)
            stack.push_async_callback(service.close)
        return AdkCopilot(pipeline, session_service=service)
    raise ValueError(f"unknown framework: {framework}")


@dataclass
class Observed:
    result: RunResult | None
    error: str | None
    wall_ms: float
    first_event_ms: float | None


async def observe(
    copilot: Any, question: str, ctx: RunContext, mode: str, timeout: float
) -> Observed:
    """One run through `astream`, timed from the outside."""
    started = time.perf_counter()
    first: float | None = None
    result: RunResult | None = None

    async def drive() -> None:
        nonlocal first, result
        async for event in copilot.astream(question, ctx, thread_id=uuid.uuid4().hex, mode=mode):
            if first is None and event["type"] in ("progress", "trace"):
                first = (time.perf_counter() - started) * 1000
            if event["type"] == "final":
                result = event["result"]

    error: str | None = None
    try:
        await asyncio.wait_for(drive(), timeout)
    except TimeoutError:
        error = "timeout"
    except Exception as exc:  # noqa: BLE001 - the harness counts every failure of a run
        error = f"{type(exc).__name__}: {str(exc)[:200]}"
    if error is None and result is None:
        error = "no final event"
    return Observed(result, error, (time.perf_counter() - started) * 1000, first)


def run_row(
    item: dict[str, Any], observed: Observed, repetition: int, keep_trace: bool = True
) -> dict[str, Any]:
    row = score_run(item, observed.result, observed.error)
    row |= {
        "repetition": repetition,
        "latency_ms": round(observed.wall_ms, 1),
        "first_event_ms": round(observed.first_event_ms, 1)
        if observed.first_event_ms is not None
        else None,
        "ttft_ms": (observed.result.metrics.get("ttft_ms") if observed.result else None),
    }
    if keep_trace and observed.result is not None:
        row["trace"] = [e.model_dump(mode="json") for e in observed.result.trace]
    return row


def context_of(item: dict[str, Any]) -> RunContext:
    try:
        return contexts_for(item)
    except (ValueError, TypeError):
        return RunContext(role="seller", seller_id="unknown")


async def run_cell(
    cell: Cell,
    config: BenchConfig,
    items: list[dict[str, Any]],
    base_llm: Any,
    make_pipeline: PipelineFactory,
    *,
    settings: Any = None,
    on_progress: Callable[[str], None] | None = None,
) -> list[dict[str, Any]]:
    """All repetitions of one cell. The first run (warm-up) is executed and discarded."""
    llm = ConfiguredLLM(base_llm, cell.temperature, None, config.thinking)
    pipeline = make_pipeline(llm)
    rows: list[dict[str, Any]] = []
    async with AsyncExitStack() as stack:
        copilot = await build_copilot(cell.framework, pipeline, stack, config.persistence, settings)
        if config.warmup and items:
            await observe(
                copilot, items[0]["question"], context_of(items[0]), cell.mode, config.run_timeout
            )
        for repetition in range(1, config.repetitions + 1):
            llm.seed = config.seed + repetition
            for item in items:
                observed = await observe(
                    copilot, item["question"], context_of(item), cell.mode, config.run_timeout
                )
                rows.append(run_row(item, observed, repetition))
            if on_progress:
                on_progress(f"{cell.label} repetition {repetition}/{config.repetitions}")
    return rows


async def run_fault(
    fault: str,
    framework: str,
    items: list[dict[str, Any]],
    base_llm: Any,
    make_pipeline: PipelineFactory,
    *,
    mode: str = "A",
    run_timeout: float = 120.0,
    persistence: str = "memory",
    settings: Any = None,
) -> list[dict[str, Any]]:
    """Runs each item with a fresh fault of one kind and classifies the outcome."""
    outcomes: list[dict[str, Any]] = []
    for item in items:
        state = FaultState.new(fault)
        llm = FaultyLLM(ConfiguredLLM(base_llm, 0.0, None, None), state)
        pipeline = make_pipeline(llm)
        pipeline.env = FaultyEnv(pipeline.env, state)
        async with AsyncExitStack() as stack:
            copilot = await build_copilot(framework, pipeline, stack, persistence, settings)
            observed = await observe(copilot, item["question"], context_of(item), mode, run_timeout)
        row = score_run(item, observed.result, observed.error)
        outcomes.append(
            {
                "item_id": item["id"],
                "category": item["category"],
                "outcome": classify(
                    observed.result is not None,
                    bool(row["failed"]),
                    row.get("route_ok"),
                    state.triggered,
                ),
                "answer_fact_ok": row.get("answer_fact_ok"),
                "retries": row.get("retries", 0),
                "fallbacks": row.get("fallbacks", 0),
                "latency_ms": round(observed.wall_ms, 1),
                "error": observed.error,
            }
        )
    return outcomes


def summarize_faults(outcomes: list[dict[str, Any]]) -> dict[str, Any]:
    from .stats import rate_summary

    applicable = [o for o in outcomes if o["outcome"] != "not_triggered"]
    return {
        "runs": len(outcomes),
        "triggered": len(applicable),
        "recovery_rate": rate_summary([o["outcome"] == "recovered" for o in applicable]),
        "survival_rate": rate_summary(
            [o["outcome"] in ("recovered", "degraded") for o in applicable]
        ),
        "crashed": sum(o["outcome"] == "crashed" for o in applicable),
        "degraded": sum(o["outcome"] == "degraded" for o in applicable),
        "recovered": sum(o["outcome"] == "recovered" for o in applicable),
    }
