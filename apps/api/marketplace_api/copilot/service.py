"""Runs a question on a framework: admission, queue, streaming, persistence and audit."""

from __future__ import annotations

import asyncio
import time
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass, field

import structlog
from agent_core.pipeline import RunResult
from agent_core.schemas import RunContext
from agent_core.telemetry import registry, span
from pydantic import BaseModel

from ..config import Settings
from ..db import Database
from ..deps import Principal
from ..services import audit
from . import store
from .engines import CopilotEngines
from .events import SQL_ROLES, EventMapper
from .gate import QueueFullError, QueueTimeoutError, RunGate, UserRateLimiter

log = structlog.get_logger(__name__)
Out = tuple[str, BaseModel]


@dataclass
class CopilotState:
    """Everything the copilot endpoints share. One instance lives on `app.state.copilot`."""

    settings: Settings
    engines: CopilotEngines
    gate: RunGate
    limiter: UserRateLimiter

    @classmethod
    def create(cls, settings: Settings, engines: CopilotEngines | None = None) -> CopilotState:
        return cls(
            settings=settings,
            engines=engines or CopilotEngines(),
            gate=RunGate(settings.copilot_max_concurrent, settings.copilot_queue_size),
            limiter=UserRateLimiter(settings.copilot_rate_per_minute),
        )


@dataclass
class PreparedRun:
    run_id: uuid.UUID
    conversation_id: uuid.UUID
    principal: Principal
    message: str
    framework: str
    mode: str
    ip: str | None = None


@dataclass
class Outcome:
    """What a finished run produced, for callers that collect instead of stream."""

    status: str = "failed"
    result: RunResult | None = None
    events: list[Out] = field(default_factory=list)


async def prepare_run(
    state: CopilotState,
    db: Database,
    principal: Principal,
    *,
    conversation_id: uuid.UUID | None,
    message: str,
    framework: str,
    mode: str,
    ip: str | None,
    record_user_message: bool = True,
) -> PreparedRun:
    """Creates the conversation (or checks that the caller owns it), stores the user message and
    a queued run. Raises NotFoundError for a conversation that is not the caller's."""
    run_id = uuid.uuid4()
    async with db.sessionmaker() as session, session.begin():
        conv = await store.get_or_create_conversation(
            session, principal.user_id, conversation_id, message
        )
        if record_user_message:
            await store.add_message(session, conv, "user", message)
        await store.create_run(
            session,
            run_id=run_id,
            conversation_id=conv,
            user_id=principal.user_id,
            framework=framework,
            mode=mode,
            model=state.engines.model_name,
            query=message,
            status="queued",
        )
    return PreparedRun(run_id, conv, principal, message, framework, mode, ip)


def run_context(principal: Principal) -> RunContext:
    return RunContext(
        user_id=str(principal.user_id), role=principal.role, seller_id=principal.seller_id
    )


async def execute(
    state: CopilotState, db: Database, prepared: PreparedRun, *, slot_held: bool = False
) -> AsyncIterator[Out]:
    """Streams the typed events of one run. The slot of the single model server is taken here
    (unless the caller holds it), the run is persisted before its closing events are sent, and a
    client that disconnects ends the run as `cancelled`."""
    settings = state.settings
    mapper = EventMapper(
        prepared.run_id,
        prepared.conversation_id,
        prepared.framework,
        prepared.mode,
        state.engines.model_name,
        allow_sql=prepared.principal.role in SQL_ROLES,
    )
    status, result, persisted, slot = "failed", None, False, False
    started = time.perf_counter()

    async def persist() -> None:
        trace = result.trace if result is not None else mapper.trace
        metrics = dict(result.metrics) if result is not None else {}
        if result is not None:
            metrics.update(
                answer_status=result.answer.status,
                plan_source=result.plan_source,
                verified=result.verified,
                guard_category=result.guard_category,
            )
        async with db.sessionmaker() as session, session.begin():
            await store.finish_run(session, prepared.run_id, status, metrics)
            await store.save_steps(session, prepared.run_id, trace)
            if result is not None:
                await store.add_message(
                    session,
                    prepared.conversation_id,
                    "assistant",
                    result.answer.markdown,
                    {
                        "run_id": str(prepared.run_id),
                        "framework": prepared.framework,
                        "mode": prepared.mode,
                        "answer": result.answer.model_dump(mode="json"),
                    },
                )
            await audit.record(
                session,
                settings,
                audit.COPILOT_RUN,
                actor_id=prepared.principal.user_id,
                resource=str(prepared.run_id),
                detail={
                    "framework": prepared.framework,
                    "mode": prepared.mode,
                    "status": status,
                    "answer_status": result.answer.status if result else None,
                    "guard_category": result.guard_category if result else None,
                    "role": prepared.principal.role,
                    "query_length": len(prepared.message),
                    "llm_calls": metrics.get("llm_calls"),
                    "tool_calls": metrics.get("tool_calls"),
                },
                ip=prepared.ip,
            )

    async def persist_once() -> None:
        nonlocal persisted
        if persisted:
            return
        persisted = True
        task = asyncio.ensure_future(persist())
        try:
            await asyncio.shield(task)
        except asyncio.CancelledError:
            await asyncio.wait({task})  # the write finishes even when the client is gone
            raise

    try:
        if not slot_held:
            position, ahead = state.gate.position()
            if ahead:
                yield mapper.queued(position, ahead)
            try:
                await state.gate.acquire(settings.copilot_queue_timeout_seconds)
                slot = True
            except QueueFullError:
                status = "rejected"
                yield mapper.error("queue_full", "The copilot is busy. Try again in a moment.")
                return
            except QueueTimeoutError:
                status = "timeout"
                yield mapper.error("queue_timeout", "The run waited too long for a free slot.")
                return
        async with db.sessionmaker() as session, session.begin():
            await store.set_status(session, prepared.run_id, "running")
        engine = await state.engines.get(prepared.framework)
        try:
            with span(
                "copilot.run",
                **{"copilot.framework": prepared.framework, "copilot.mode": prepared.mode},
            ):
                async with asyncio.timeout(settings.copilot_run_timeout_seconds):
                    async for event in engine.astream(
                        prepared.message,
                        run_context(prepared.principal),
                        thread_id=str(prepared.conversation_id),
                        mode=prepared.mode,
                    ):
                        if event["type"] == "final":
                            result = event["result"]
                            continue
                        for out in mapper.map(event):
                            yield out
        except TimeoutError:
            status = "timeout"
            yield mapper.error("run_timeout", "The run took too long and was stopped.")
            return
        assert result is not None  # noqa: S101
        status = "finished"
        await persist_once()
        for out in mapper.finish(result, status):
            yield out
    except (asyncio.CancelledError, GeneratorExit):
        status = "cancelled"
        raise
    except Exception:
        log.exception(
            "copilot_run_failed", run_id=str(prepared.run_id), framework=prepared.framework
        )
        status = "failed"
        yield mapper.error("internal_error", "The run failed. The incident was logged.")
    finally:
        if slot:
            state.gate.release()
        await persist_once()
        elapsed = time.perf_counter() - started
        registry.inc(
            "copilot_runs_total",
            framework=prepared.framework,
            mode=prepared.mode,
            status=status,
        )
        registry.observe("copilot_run_seconds", elapsed, framework=prepared.framework)
        log.info(
            "copilot_run",
            run_id=str(prepared.run_id),
            framework=prepared.framework,
            mode=prepared.mode,
            status=status,
            duration_ms=round(elapsed * 1000, 1),
        )


async def collect(stream: AsyncIterator[Out]) -> Outcome:
    outcome = Outcome()
    async for name, model in stream:
        outcome.events.append((name, model))
        if name == "run_finished":
            outcome.status = getattr(model, "status", "finished")
        elif name == "error":
            outcome.status = getattr(model, "code", "failed")
    return outcome
