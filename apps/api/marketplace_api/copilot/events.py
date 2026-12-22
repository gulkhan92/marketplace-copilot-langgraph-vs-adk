"""Maps the normalized events of a framework adapter to the typed events of the HTTP stream.

Adapter events: run_started, progress, trace (a TraceEvent), interrupt, final (a RunResult).
Stream events: see `models.EVENT_MODELS`. Each trace event is sent as `trace`; a plan trace
event additionally becomes `plan`, and a tool trace event becomes `tool_call` and `tool_result`.
The answer is composed deterministically, so its `token` events chunk the finished text; they are
not tokens of a model."""

from __future__ import annotations

import re
import uuid
from collections.abc import Iterator
from typing import Any

from agent_core.pipeline import RunResult
from agent_core.schemas import TraceEvent
from pydantic import BaseModel

from .models import (
    AnswerOut,
    ChartOut,
    CitationsOut,
    ErrorOut,
    NeedsInput,
    PlanOut,
    PlanTask,
    Queued,
    RunFinished,
    RunStarted,
    StepStarted,
    TokenOut,
    ToolCallOut,
    ToolResultOut,
    TraceOut,
)

SUMMARY_CHARS = 200
# Generated SQL shows the shape of the warehouse, so only roles that work with the data see it.
SQL_ROLES = frozenset({"admin", "analyst"})
SQL_KEYS = ("sql", "statement", "query_sql", "generated_sql")


def redact_sql(detail: dict[str, Any], allowed: bool) -> dict[str, Any]:
    """The detail of a trace event without its SQL text, unless the role may see it."""
    if allowed:
        return detail
    return {k: ("[hidden for your role]" if k in SQL_KEYS else v) for k, v in detail.items()}


Out = tuple[str, BaseModel]


def chunks(text: str) -> Iterator[str]:
    """Words with their trailing whitespace: a client appends them, and joined they reproduce
    the text exactly."""
    yield from re.findall(r"\s*\S+\s*|\s+", text)


def trace_out(event: TraceEvent, allow_sql: bool = True) -> TraceOut:
    detail = redact_sql(dict(event.detail), allow_sql)
    node = detail.pop("node", None)
    return TraceOut(
        seq=event.seq,
        type=event.type,
        name=event.name,
        node=node,
        duration_ms=event.duration_ms,
        tokens_in=event.tokens_in,
        tokens_out=event.tokens_out,
        ok=event.ok,
        detail=detail,
    )


def plan_out(event: TraceEvent, source: str) -> PlanOut:
    d = event.detail
    tasks = [PlanTask(**t) for t in d.get("tasks", [])]
    workers = [t.worker for t in tasks]
    action = str(d.get("action", "answer"))
    if action != "answer":
        intent = action
    else:
        intent = "multi" if len(set(workers)) > 1 else (workers[0] if workers else "answer")
    if d.get("intent"):
        intent = str(d["intent"])
    return PlanOut(
        action=action,
        intent=intent,
        rephrased_query=d.get("rephrased_query"),
        language=d.get("language"),
        tasks=tasks,
        source=source,
    )


class EventMapper:
    """Stateful per run: knows the run identity and whether the plan was sent."""

    def __init__(
        self,
        run_id: uuid.UUID,
        conversation_id: uuid.UUID,
        framework: str,
        mode: str,
        model: str,
        allow_sql: bool = True,
    ):
        self.allow_sql = allow_sql
        self.run_id, self.conversation_id = run_id, conversation_id
        self.framework, self.mode, self.model = framework, mode, model
        self.plan_sent = False
        self.trace: list[TraceEvent] = []

    def queued(self, position: int, ahead: int) -> Out:
        return "queued", Queued(position=position, ahead=ahead)

    def error(self, code: str, message: str) -> Out:
        return "error", ErrorOut(code=code, message=message, run_id=self.run_id)

    def map(self, event: dict[str, Any]) -> Iterator[Out]:
        kind = event["type"]
        if kind == "run_started":
            yield (
                "run_started",
                RunStarted(
                    run_id=self.run_id,
                    conversation_id=self.conversation_id,
                    framework=self.framework,  # type: ignore[arg-type]
                    mode=self.mode,  # type: ignore[arg-type]
                    model=self.model,
                ),
            )
        elif kind == "progress":
            if event.get("event") == "step_started":
                yield "step_started", StepStarted(node=str(event.get("node", "")))
        elif kind == "trace":
            traced: TraceEvent = event["event"]
            self.trace.append(traced)
            if traced.type == "tool":
                node = traced.detail.get("node")
                yield "tool_call", ToolCallOut(name=traced.name, node=node)
                yield (
                    "tool_result",
                    ToolResultOut(
                        name=traced.name,
                        ok=traced.ok,
                        duration_ms=traced.duration_ms,
                        summary=str(traced.detail.get("error", ""))[:SUMMARY_CHARS],
                    ),
                )
            if traced.type == "plan" and not self.plan_sent and "action" in traced.detail:
                self.plan_sent = True
                yield (
                    "plan",
                    plan_out(traced, "router" if traced.name == "router_decision" else "llm"),
                )
            yield "trace", trace_out(traced, self.allow_sql)
        elif kind == "interrupt":
            yield "needs_input", NeedsInput(payload=dict(event.get("payload") or {}))

    def finish(self, result: RunResult, status: str) -> Iterator[Out]:
        """The events that close a run: tokens, answer, charts, citations and the metrics."""
        if not self.plan_sent and result.plan is not None:
            yield "plan", self._plan_from_result(result)
        answer = result.answer
        for piece in chunks(answer.markdown):
            yield "token", TokenOut(text=piece)
        yield (
            "answer",
            AnswerOut(
                status=answer.status,
                language=answer.language,
                markdown=answer.markdown,
                route=list(answer.route),
                follow_ups=list(answer.follow_ups),
                indicative_only=answer.indicative_only,
                verified=result.verified,
                plan_source=result.plan_source,
            ),
        )
        for chart in answer.charts:
            yield "chart", ChartOut(chart=chart)
        if answer.citations:
            yield "citations", CitationsOut(citations=answer.citations)
        yield "run_finished", RunFinished(run_id=self.run_id, status=status, metrics=result.metrics)

    def _plan_from_result(self, result: RunResult) -> PlanOut:
        plan = result.plan
        assert plan is not None  # noqa: S101
        workers = [t.worker for t in plan.tasks]
        intent = (
            plan.action
            if plan.action != "answer"
            else ("multi" if len(set(workers)) > 1 else workers[0])
        )
        return PlanOut(
            action=plan.action,
            intent=intent,
            rephrased_query=plan.rephrased_query,
            language=plan.language,
            tasks=[
                PlanTask(task_id=t.task_id, worker=t.worker, instruction=t.instruction[:200])
                for t in plan.tasks
            ],
            source="router" if result.plan_source == "fallback_router" else result.plan_source,
        )


def encode_sse(name: str, model: BaseModel) -> str:
    """One server sent event. The data is a single JSON line."""
    return f"event: {name}\ndata: {model.model_dump_json()}\n\n"
