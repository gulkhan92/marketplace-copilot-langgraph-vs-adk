"""Public entry point of the LangGraph adapter.

    copilot = LangGraphCopilot(pipeline, checkpointer=saver)
    async for event in copilot.astream("question", ctx, thread_id=conversation_id): ...
    result = await copilot.arun("question", ctx)

It sets the identity in config["configurable"] (the only place nodes read it from), refuses to
touch a thread that belongs to another identity, streams normalized events and returns the same
RunResult as the reference pipeline, so the benchmark scores both the same way."""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator
from typing import Any

from agent_core import composer
from agent_core.guards import detect_language
from agent_core.pipeline import AgentPipeline, RunResult
from agent_core.recorder import summarize_events
from agent_core.schemas import (
    Fact,
    FinalAnswer,
    RunContext,
    SupervisorPlan,
    TraceEvent,
    WorkerResult,
)
from langgraph.types import Command

from .common import IdentityError, principal
from .graph import build_graph, new_thread_id
from .settings import GraphOptions
from .trace import StreamNormalizer

PENDING_TEXT = {
    "en": "An administrator must approve a database query before it runs.",
    "pt": "Um administrador precisa aprovar uma consulta ao banco antes de ela ser executada.",
}


class LangGraphCopilot:
    framework = "langgraph"

    def __init__(
        self,
        pipeline: AgentPipeline,
        *,
        checkpointer: Any = None,
        options: GraphOptions | None = None,
    ) -> None:
        self.pipeline = pipeline
        self.options = options or GraphOptions()
        self.checkpointer = checkpointer
        self.graph = build_graph(pipeline, self.options).compile(
            checkpointer=checkpointer, name="marketplace_copilot"
        )

    # ------------------------------------------------------------------------------------------
    def _config(self, thread_id: str, ctx: RunContext, **flags: Any) -> dict[str, Any]:
        configurable: dict[str, Any] = {
            "thread_id": thread_id,
            "identity": ctx.model_dump(mode="json"),
        }
        configurable.update({k: v for k, v in flags.items() if v is not None})
        return {"configurable": configurable, "recursion_limit": self.options.recursion_limit}

    async def _assert_owner(self, config: dict[str, Any], ctx: RunContext) -> dict[str, Any] | None:
        """A thread can be used only by the identity that created it. Returns its state values."""
        if self.checkpointer is None:
            return None
        snapshot = await self.graph.aget_state(config)  # type: ignore[arg-type]
        values = snapshot.values or {}
        owner = values.get("identity")
        if owner and principal(owner) != principal(ctx):
            raise IdentityError("this conversation belongs to another user")
        return values

    # ------------------------------------------------------------------------------------------
    async def astream(
        self,
        question: str,
        ctx: RunContext,
        *,
        thread_id: str | None = None,
        mode: str = "A",
        interactive: bool | None = None,
        require_sql_approval: bool | None = None,
    ) -> AsyncIterator[dict[str, Any]]:
        """Runs one turn and yields normalized events, ending with {"type": "final", "result"}."""
        thread_id = thread_id or new_thread_id()
        config = self._config(
            thread_id, ctx, interactive=interactive, require_sql_approval=require_sql_approval
        )
        await self._assert_owner(config, ctx)
        payload = {"question": question, "mode": mode}
        async for event in self._drive(payload, config, thread_id, ctx, question):
            yield event

    async def astream_resume(
        self,
        thread_id: str,
        decision: Any,
        ctx: RunContext,
        *,
        approver: RunContext | None = None,
    ) -> AsyncIterator[dict[str, Any]]:
        """Continues a run that paused on an interrupt. `ctx` is the owner of the thread and
        stays the data scope. SQL approval must come from an admin (`approver`)."""
        config = self._config(thread_id, ctx)
        values = await self._assert_owner(config, ctx)
        if not values:
            raise KeyError("unknown conversation")
        pending = await self.pending_interrupts(thread_id, ctx)
        if not pending:
            raise ValueError("the conversation is not waiting for input")
        kind = (pending[0].get("payload") or {}).get("type")
        if kind == "sql_approval":
            if approver is None or approver.role != "admin":
                raise PermissionError("only an admin can approve a database query")
            approved = (
                decision if isinstance(decision, bool) else bool((decision or {}).get("approved"))
            )
            decision = {"approved": approved, "approver": approver.user_id or approver.role}
        started_question = values.get("question", "")
        async for event in self._drive(
            Command(resume=decision), config, thread_id, ctx, started_question
        ):
            yield event

    async def _drive(
        self,
        graph_input: Any,
        config: dict[str, Any],
        thread_id: str,
        ctx: RunContext,
        question: str,
    ) -> AsyncIterator[dict[str, Any]]:
        normalizer = StreamNormalizer()
        started = time.perf_counter()
        state: dict[str, Any] = {}
        interrupts: list[dict[str, Any]] = []
        yield {"type": "run_started", "thread_id": thread_id, "run_id": ctx.run_id}
        async for part in self.graph.astream(
            graph_input,
            config,
            stream_mode=["updates", "custom", "values"],
            version="v2",
        ):
            if part["type"] == "values":
                state = part["data"]
                continue
            for event in normalizer.feed(part):
                if event["type"] == "interrupt":
                    interrupts.append(event)
                yield event
        total_ms = (time.perf_counter() - started) * 1000
        result = self._result(state, interrupts, total_ms, thread_id, question)
        yield {"type": "final", "result": result}

    async def arun(self, question: str, ctx: RunContext, **kwargs: Any) -> RunResult:
        result: RunResult | None = None
        async for event in self.astream(question, ctx, **kwargs):
            if event["type"] == "final":
                result = event["result"]
        assert result is not None  # noqa: S101
        return result

    async def aresume(
        self, thread_id: str, decision: Any, ctx: RunContext, *, approver: RunContext | None = None
    ) -> RunResult:
        result: RunResult | None = None
        async for event in self.astream_resume(thread_id, decision, ctx, approver=approver):
            if event["type"] == "final":
                result = event["result"]
        assert result is not None  # noqa: S101
        return result

    def run(self, question: str, ctx: RunContext, **kwargs: Any) -> RunResult:
        """Blocking form for scripts and the benchmark harness (in-memory state only: a
        Postgres pool belongs to one event loop)."""
        return asyncio.run(self.arun(question, ctx, **kwargs))

    # ------------------------------------------------------------------------------------------
    async def pending_interrupts(self, thread_id: str, ctx: RunContext) -> list[dict[str, Any]]:
        if self.checkpointer is None:
            return []
        config = self._config(thread_id, ctx)
        await self._assert_owner(config, ctx)
        snapshot = await self.graph.aget_state(config)  # type: ignore[arg-type]
        return [
            {"id": i.id, "payload": i.value} for task in snapshot.tasks for i in task.interrupts
        ]

    async def messages(self, thread_id: str, ctx: RunContext) -> list[dict[str, str]]:
        """The conversation history of a thread, for its owner only."""
        values = await self._assert_owner(self._config(thread_id, ctx), ctx)
        return list((values or {}).get("messages", []))

    # ------------------------------------------------------------------------------------------
    def _result(
        self,
        state: dict[str, Any],
        interrupts: list[dict[str, Any]],
        total_ms: float,
        thread_id: str,
        question: str,
    ) -> RunResult:
        trace = [TraceEvent.model_validate(e) for e in state.get("trace", [])]
        plan = SupervisorPlan.model_validate(state["plan"]) if state.get("plan") else None
        results = [WorkerResult.model_validate(r) for r in state.get("results", [])]
        guard = state.get("guard") or {}
        extras: dict[str, Any] = {"thread_id": thread_id, "framework": self.framework}
        if interrupts:
            language = plan.language if plan else detect_language(question)
            payload = interrupts[-1]["payload"] or {}
            extras.update(interrupted=True, interrupt=payload, interrupt_id=interrupts[-1]["id"])
            if payload.get("type") == "clarification":
                answer = composer.clarify_answer(language, payload.get("question", ""))
            else:
                answer = FinalAnswer(
                    language=language, status="clarify", markdown=PENDING_TEXT[language]
                )
        else:
            answer = FinalAnswer.model_validate(state["answer"])
        return RunResult(
            answer=answer,
            plan=plan,
            results=results,
            trace=trace,
            metrics=summarize_events(trace, total_ms),
            plan_source=state.get("plan_source", ""),
            guard_category=None if guard.get("allowed", True) else guard.get("category"),
            verified=state.get("verified", True),
            facts=[Fact.model_validate(f) for f in state.get("facts", [])],
            extras=extras,
        )
