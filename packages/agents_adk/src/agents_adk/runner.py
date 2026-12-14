"""Public entry point of the ADK adapter. It mirrors `LangGraphCopilot`:

    copilot = AdkCopilot(pipeline, session_service=svc)
    async for event in copilot.astream("question", ctx, thread_id=conversation_id): ...
    result = await copilot.arun("question", ctx)

The identity goes into the session state of each invocation (`temp:identity`, never persisted)
and sessions are keyed by it, so another identity cannot reach a conversation. Streamed events
are normalized from ADK events, and the final RunResult is rebuilt from the events stored in the
session, so a run that paused and resumed in another process still reports its whole trace."""

from __future__ import annotations

import asyncio
import time
import uuid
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
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.adk.workflow.utils._workflow_hitl_utils import create_request_input_response
from google.genai import types

from .models import ChatModelLlm
from .settings import AdkOptions
from .trace import REQUEST_CONFIRMATION, REQUEST_INPUT, EventNormalizer, interrupt_payload
from .workflow import build_workflow, build_workflow_b

APP_NAME = "marketplace_copilot"
PENDING_TEXT = {
    "en": "An administrator must approve a database query before it runs.",
    "pt": "Um administrador precisa aprovar uma consulta ao banco antes de ela ser executada.",
}


class IdentityError(PermissionError):
    """The caller is not the owner of the conversation."""


def user_id_of(ctx: RunContext) -> str:
    """The session owner key. Sessions are looked up by it, so identities cannot share one."""
    return "|".join(str(p) for p in (ctx.user_id or "-", ctx.role, ctx.seller_id or "-"))


class AdkCopilot:
    framework = "adk"

    def __init__(
        self,
        pipeline: AgentPipeline,
        *,
        model: Any = None,
        session_service: Any = None,
        options: AdkOptions | None = None,
    ) -> None:
        self.pipeline = pipeline
        self.options = options or AdkOptions()
        self.model = model if model is not None else ChatModelLlm.wrap(pipeline.llm)
        self.session_service = session_service or InMemorySessionService()
        self.workflows = {
            "A": build_workflow(pipeline, self.model, self.options),
            "B": build_workflow_b(pipeline, self.model, self.options),
        }
        self.runners = {
            mode: Runner(
                app_name=APP_NAME,
                node=workflow,
                session_service=self.session_service,
                auto_create_session=True,
            )
            for mode, workflow in self.workflows.items()
        }

    # ------------------------------------------------------------------------------------------
    def _state_delta(self, ctx: RunContext, flags: dict[str, Any]) -> dict[str, Any]:
        return {
            "temp:identity": ctx.model_dump(mode="json"),
            "temp:interactive": flags["interactive"],
            "temp:require_sql_approval": flags["require_sql_approval"],
            "flags": flags,  # persisted, so a resume in another process repeats the same run
        }

    def _flags(
        self, interactive: bool | None, require_sql_approval: bool | None, mode: str = "A"
    ) -> dict[str, Any]:
        return {
            "mode": mode,
            "interactive": self.options.interactive if interactive is None else interactive,
            "require_sql_approval": (
                self.options.require_sql_approval
                if require_sql_approval is None
                else require_sql_approval
            ),
        }

    async def _session(self, ctx: RunContext, thread_id: str) -> Any:
        return await self.session_service.get_session(
            app_name=APP_NAME, user_id=user_id_of(ctx), session_id=thread_id
        )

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
        if mode not in self.workflows:
            raise ValueError("mode must be 'A' or 'B'")
        thread_id = thread_id or uuid.uuid4().hex
        flags = self._flags(interactive, require_sql_approval, mode)
        message = types.Content(role="user", parts=[types.Part(text=question)])
        async for event in self._drive(message, ctx, thread_id, flags, question):
            yield event

    async def astream_resume(
        self,
        thread_id: str,
        decision: Any,
        ctx: RunContext,
        *,
        approver: RunContext | None = None,
    ) -> AsyncIterator[dict[str, Any]]:
        session = await self._session(ctx, thread_id)
        if session is None:
            raise KeyError("unknown conversation")
        pending = self._pending(session)
        if not pending:
            raise ValueError("the conversation is not waiting for input")
        call = pending[0]
        delta: dict[str, Any] = {}
        if call["name"] == REQUEST_CONFIRMATION:
            if approver is None or approver.role != "admin":
                raise PermissionError("only an admin can approve a database query")
            approved = (
                decision if isinstance(decision, bool) else bool((decision or {}).get("approved"))
            )
            part = types.Part(
                function_response=types.FunctionResponse(
                    id=call["id"], name=REQUEST_CONFIRMATION, response={"confirmed": approved}
                )
            )
            delta["approval"] = {
                "approved": approved,
                "approver": approver.user_id or approver.role,
            }
        else:
            part = create_request_input_response(call["id"], {"reply": str(decision)})
        flags = dict(session.state.get("flags") or self._flags(None, None))
        message = types.Content(role="user", parts=[part])
        question = (session.state.get("history") or [{}])[-1].get("content", "")
        async for event in self._drive(message, ctx, thread_id, flags, question, extra_delta=delta):
            yield event

    async def _drive(
        self,
        message: types.Content,
        ctx: RunContext,
        thread_id: str,
        flags: dict[str, Any],
        question: str,
        extra_delta: dict[str, Any] | None = None,
    ) -> AsyncIterator[dict[str, Any]]:
        normalizer = EventNormalizer()
        started = time.perf_counter()
        interrupts: list[dict[str, Any]] = []
        yield {"type": "run_started", "thread_id": thread_id, "run_id": ctx.run_id}
        async for adk_event in self.runners[flags.get("mode", "A")].run_async(
            user_id=user_id_of(ctx),
            session_id=thread_id,
            new_message=message,
            state_delta={**self._state_delta(ctx, flags), **(extra_delta or {})},
        ):
            for event in normalizer.feed(adk_event):
                if event["type"] == "interrupt":
                    interrupts.append(event)
                yield event
        total_ms = (time.perf_counter() - started) * 1000
        session = await self._session(ctx, thread_id)
        result = self._result(session, interrupts, total_ms, thread_id, question)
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
        """Blocking form for scripts and the benchmark harness."""
        return asyncio.run(self.arun(question, ctx, **kwargs))

    # ------------------------------------------------------------------------------------------
    @staticmethod
    def _pending(session: Any) -> list[dict[str, Any]]:
        """Requests for human input without an answer yet, oldest first."""
        calls: dict[str, dict[str, Any]] = {}
        for event in session.events:
            if not event.content:
                continue
            for call in event.get_function_calls():
                if call.name in (REQUEST_INPUT, REQUEST_CONFIRMATION) and call.id:
                    calls[call.id] = {
                        "id": call.id,
                        "name": call.name,
                        "payload": interrupt_payload(call),
                    }
            for response in event.get_function_responses():
                calls.pop(response.id or "", None)
        return list(calls.values())

    async def pending_interrupts(self, thread_id: str, ctx: RunContext) -> list[dict[str, Any]]:
        session = await self._session(ctx, thread_id)
        if session is None:
            return []
        return [{"id": c["id"], "payload": c["payload"]} for c in self._pending(session)]

    async def messages(self, thread_id: str, ctx: RunContext) -> list[dict[str, str]]:
        """The conversation history, for its owner only."""
        session = await self._session(ctx, thread_id)
        return list(session.state.get("history") or []) if session else []

    # ------------------------------------------------------------------------------------------
    @staticmethod
    def _turn_events(session: Any) -> list[Any]:
        """The events of the latest turn: from the last plain user message onwards. A reply to a
        request for input is a function response, so it stays in the turn of its question."""
        start = 0
        for i, event in enumerate(session.events):
            if (
                event.author == "user"
                and event.content
                and any(p.text for p in event.content.parts or [])
            ):
                start = i
        return session.events[start:]

    def _result(
        self,
        session: Any,
        interrupts: list[dict[str, Any]],
        total_ms: float,
        thread_id: str,
        question: str,
    ) -> RunResult:
        normalizer = EventNormalizer()
        envelope: dict[str, Any] = {}
        for event in self._turn_events(session):
            normalizer.feed(event)
            if isinstance(event.output, dict) and "identity" in event.output:
                envelope = event.output
        trace: list[TraceEvent] = normalizer.events
        plan = SupervisorPlan.model_validate(envelope["plan"]) if envelope.get("plan") else None
        extras: dict[str, Any] = {"thread_id": thread_id, "framework": "adk"}
        open_calls = self._pending(session)
        if open_calls:
            language = plan.language if plan else detect_language(question)
            payload = open_calls[-1]["payload"] or {}
            extras.update(interrupted=True, interrupt=payload, interrupt_id=open_calls[-1]["id"])
            if payload.get("type") == "clarification":
                answer = composer.clarify_answer(language, payload.get("question", ""))
            else:
                answer = FinalAnswer(
                    language=language, status="clarify", markdown=PENDING_TEXT[language]
                )
        else:
            answer = FinalAnswer.model_validate(envelope["answer"])
        guard = envelope.get("guard") or {}
        return RunResult(
            answer=answer,
            plan=plan,
            results=[WorkerResult.model_validate(r) for r in envelope.get("results", [])],
            trace=trace,
            metrics=summarize_events(trace, total_ms),
            plan_source=envelope.get("source", ""),
            guard_category=None if guard.get("allowed", True) else guard.get("category"),
            verified=envelope.get("verified", True),
            facts=[Fact.model_validate(f) for f in envelope.get("facts", [])],
            extras=extras,
        )
