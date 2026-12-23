"""Copilot endpoints: streaming chat, comparison, conversations, runs and feedback."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import StreamingResponse

from ..copilot import store
from ..copilot.engines import UnknownFrameworkError
from ..copilot.events import SQL_ROLES, encode_sse, plan_out, redact_sql, trace_out
from ..copilot.examples import ExampleList, for_role
from ..copilot.models import (
    FRAMEWORKS,
    AnswerOut,
    ChatRequest,
    CompareRequest,
    CompareResponse,
    ConversationList,
    ConversationOut,
    CopilotStatus,
    ErrorOut,
    FeedbackOut,
    FeedbackRequest,
    LlmStatus,
    MessageOut,
    PlanOut,
    QueueStatus,
    RunOut,
    RunSummary,
    StepOut,
)
from ..copilot.service import CopilotState, collect, execute, prepare_run
from ..db import Database
from ..deps import Principal, client_ip, get_database, require_permission
from ..errors import ProblemError, problem_responses
from ..security.permissions import Permission, Role

router = APIRouter(prefix="/copilot", tags=["copilot"])
User = Annotated[Principal, Depends(require_permission(Permission.COPILOT_USE))]
COMMON = problem_responses(401, 403, 404, 422, 429, 503)
SSE_HEADERS = {"Cache-Control": "no-store", "X-Accel-Buffering": "no", "Connection": "keep-alive"}


def get_state(request: Request) -> CopilotState:
    state: CopilotState = request.app.state.copilot
    return state


State = Annotated[CopilotState, Depends(get_state)]
Db = Annotated[Database, Depends(get_database)]


async def admit(state: CopilotState, principal: Principal, frameworks: list[str]) -> None:
    """Checks that happen before anything is stored or streamed, so they are plain HTTP errors."""
    for framework in frameworks:
        if framework not in state.engines.available():
            raise ProblemError(
                503,
                "framework-unavailable",
                "Framework unavailable",
                f"'{framework}' is not enabled.",
            )
    llm = await state.engines.health(
        state.settings.llm_probe_timeout_seconds, state.settings.llm_probe_ttl_seconds
    )
    if llm.status == "down":
        raise ProblemError(
            503,
            "llm-unavailable",
            "The language model is not available",
            "The model server does not answer, so the copilot cannot run. "
            "Dashboards and reports are not affected. Try again in a moment.",
            {"Retry-After": "15"},
        )
    wait = state.limiter.check(str(principal.user_id))
    if wait is not None:
        raise ProblemError(
            429,
            "copilot-rate-limit",
            "Too many copilot requests",
            "Wait a moment before asking again.",
            {"Retry-After": str(int(wait) + 1)},
        )
    if state.gate.would_overflow():
        raise ProblemError(
            503,
            "copilot-busy",
            "The copilot is busy",
            "The queue for the model server is full. Try again shortly.",
            {"Retry-After": "10"},
        )


def not_found() -> ProblemError:
    return ProblemError(404, "not-found", "Not found", "No such conversation or run.")


@router.get(
    "/status",
    response_model=CopilotStatus,
    summary="Copilot availability",
    description=(
        "Reports whether the model server answers and how busy the queue is. A `down` model "
        "server does not affect any other endpoint. The result is cached for a few seconds."
    ),
    responses=problem_responses(401, 403),
)
async def status(principal: User, state: State) -> CopilotStatus:
    llm = await state.engines.health(
        state.settings.llm_probe_timeout_seconds, state.settings.llm_probe_ttl_seconds
    )
    gate = state.gate
    return CopilotStatus(
        available=llm.status != "down",
        llm=LlmStatus(status=llm.status, model=state.engines.model_name, detail=llm.detail),
        frameworks=state.engines.available(),
        queue=QueueStatus(
            running=gate.running,
            waiting=gate.waiting,
            max_concurrent=gate.max_concurrent,
            max_queue=gate.max_queue,
        ),
    )


@router.get(
    "/examples",
    response_model=ExampleList,
    summary="Example prompts for the caller's role",
    responses=problem_responses(401, 403),
)
async def examples(principal: User) -> ExampleList:
    return ExampleList(examples=for_role(principal.role))


@router.post(
    "/chat",
    summary="Ask the copilot (server sent events)",
    description=(
        "Streams typed events: `queued`, `run_started`, `step_started`, `trace`, `plan`, "
        "`tool_call`, `tool_result`, `token`, `answer`, `chart`, `citations`, `needs_input`, "
        "`run_finished` and `error`. Every event is `event: <name>` plus one JSON line of data."
    ),
    response_class=StreamingResponse,
    responses={200: {"content": {"text/event-stream": {}}}, **COMMON},
)
async def chat(
    body: ChatRequest, request: Request, principal: User, state: State, db: Db
) -> StreamingResponse:
    await admit(state, principal, [body.framework])
    try:
        prepared = await prepare_run(
            state,
            db,
            principal,
            conversation_id=body.conversation_id,
            message=body.message,
            framework=body.framework,
            mode=body.mode,
            ip=client_ip(request),
        )
    except store.NotFoundError:
        raise not_found() from None

    async def stream() -> AsyncIterator[str]:
        async for name, model in execute(state, db, prepared):
            yield encode_sse(name, model)

    return StreamingResponse(stream(), media_type="text/event-stream", headers=SSE_HEADERS)


@router.post(
    "/compare",
    response_model=CompareResponse,
    summary="Run both frameworks on one message",
    description=(
        "Runs LangGraph and then ADK on the same message and returns both results. The runs are "
        "sequential, so the timings are not a controlled benchmark."
    ),
    responses=COMMON,
)
async def compare(
    body: CompareRequest, request: Request, principal: User, state: State, db: Db
) -> CompareResponse:
    await admit(state, principal, list(FRAMEWORKS))
    ip = client_ip(request)
    try:
        first = await prepare_run(
            state,
            db,
            principal,
            conversation_id=body.conversation_id,
            message=body.message,
            framework=FRAMEWORKS[0],
            mode=body.mode,
            ip=ip,
        )
        second = await prepare_run(
            state,
            db,
            principal,
            conversation_id=first.conversation_id,
            message=body.message,
            framework=FRAMEWORKS[1],
            mode=body.mode,
            ip=ip,
            record_user_message=False,
        )
    except store.NotFoundError:
        raise not_found() from None
    runs: list[RunSummary] = []
    # One slot for both runs, so no other request is measured in between.
    from ..copilot.gate import QueueFullError, QueueTimeoutError

    try:
        await state.gate.acquire(state.settings.copilot_queue_timeout_seconds)
    except (QueueFullError, QueueTimeoutError):
        raise ProblemError(
            503,
            "copilot-busy",
            "The copilot is busy",
            "No free slot for the comparison.",
            {"Retry-After": "10"},
        ) from None
    try:
        for prepared in (first, second):
            outcome = await collect(execute(state, db, prepared, slot_held=True))
            runs.append(summarize(prepared, outcome))
    finally:
        state.gate.release()
    return CompareResponse(conversation_id=first.conversation_id, mode=body.mode, runs=runs)


def summarize(prepared, outcome) -> RunSummary:  # noqa: ANN001
    by_name: dict[str, list] = {}
    for name, model in outcome.events:
        by_name.setdefault(name, []).append(model)
    answer: AnswerOut | None = (by_name.get("answer") or [None])[0]
    plan: PlanOut | None = (by_name.get("plan") or [None])[0]
    error: ErrorOut | None = (by_name.get("error") or [None])[0]
    finished = (by_name.get("run_finished") or [None])[0]
    return RunSummary(
        framework=prepared.framework,
        run_id=prepared.run_id,
        status=outcome.status if finished is None else finished.status,
        plan=plan,
        answer=answer,
        charts=[c.chart for c in by_name.get("chart", [])],
        citations=[c for m in by_name.get("citations", []) for c in m.citations],
        metrics=finished.metrics if finished else {},
        trace=by_name.get("trace", []),
        error=error,
    )


@router.get(
    "/conversations", response_model=ConversationList, summary="Own conversations", responses=COMMON
)
async def conversations(principal: User, db: Db) -> ConversationList:
    async with db.sessionmaker() as session:
        rows = await store.list_conversations(session, principal.user_id)
    return ConversationList(conversations=[ConversationOut(**r) for r in rows])


@router.get(
    "/conversations/{conversation_id}",
    response_model=ConversationOut,
    summary="A conversation with its messages",
    responses=COMMON,
)
async def conversation(conversation_id: uuid.UUID, principal: User, db: Db) -> ConversationOut:
    async with db.sessionmaker() as session:
        try:
            row = await store.get_conversation(session, principal.user_id, conversation_id)
        except store.NotFoundError:
            raise not_found() from None
    return ConversationOut(**{**row, "messages": [MessageOut(**m) for m in row["messages"]]})


@router.get(
    "/runs/{run_id}",
    response_model=RunOut,
    summary="A run with its normalized trace",
    description="The owner, or an administrator, can read a run.",
    responses=COMMON,
)
async def run_detail(run_id: uuid.UUID, principal: User, db: Db) -> RunOut:
    async with db.sessionmaker() as session:
        try:
            row = await store.get_run(
                session, run_id, principal.user_id, any_owner=principal.role == Role.ADMIN.value
            )
        except store.NotFoundError:
            raise not_found() from None
    show_sql = principal.role in SQL_ROLES
    return RunOut(
        run_id=row["run_id"],
        conversation_id=row["conversation_id"],
        framework=row["framework"],
        mode=row["mode"],
        model=row["model"],
        status=row["status"],
        query=row["query"],
        metrics=row["metrics"],
        started_at=row["started_at"],
        finished_at=row["finished_at"],
        steps=[
            StepOut(**{**s, "payload": redact_sql(s["payload"], show_sql)}) for s in row["steps"]
        ],
    )


@router.post(
    "/runs/{run_id}/feedback",
    response_model=FeedbackOut,
    status_code=201,
    summary="Thumbs up or down on an answer",
    responses=COMMON,
)
async def feedback(
    run_id: uuid.UUID, body: FeedbackRequest, principal: User, db: Db, response: Response
) -> FeedbackOut:
    async with db.sessionmaker() as session, session.begin():
        try:
            fid = await store.add_feedback(
                session, run_id, principal.user_id, body.rating, body.reason
            )
        except store.NotFoundError:
            raise not_found() from None
    return FeedbackOut(feedback_id=fid, run_id=run_id, rating=body.rating)


__all__ = ["router", "plan_out", "trace_out", "UnknownFrameworkError"]
