"""Worker subgraphs. Each worker is a small StateGraph with a bounded loop and at most four
tools: analytics (spec, repair, guarded SQL fallback with optional approval), reviews
(retrieve, summarize) and forecast (one tool). The model calls and tools come from agent_core."""

from __future__ import annotations

import time
from typing import Any

from agent_core.pipeline import AgentPipeline, ReviewEvidence
from agent_core.recorder import RunRecorder
from agent_core.schemas import SupervisorPlan, WorkerResult, WorkerTask
from agent_core.tools import ToolError, check_sql
from langchain_core.runnables import RunnableConfig
from langgraph.errors import NodeError
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from .common import blocking, ctx_from_config, emit, events, labelled, option
from .settings import GraphOptions
from .state import WorkerState

SQL_ATTEMPTS = 2


def _task(state: WorkerState) -> WorkerTask:
    return WorkerTask.model_validate(state["task"])


def _error_result(task: WorkerTask, message: str) -> dict[str, Any]:
    return WorkerResult(
        task_id=task.task_id, worker=task.worker, status="error", error=message
    ).model_dump(mode="json")


def _finish_factory(worker: str):
    @labelled(worker)
    async def finish(state: WorkerState) -> dict[str, Any]:
        rec = RunRecorder()
        task = _task(state)
        result = state.get("wresult") or _error_result(task, "The worker produced no result.")
        rec.add(
            "worker",
            f"worker:{worker}",
            duration_ms=(time.perf_counter() - state.get("t0", time.perf_counter())) * 1000,
            ok=result["status"] != "error",
            task=task.task_id,
        )
        return {"results": [result], "trace": events(rec)}

    return finish


def worker_error_handler(state: dict[str, Any], error: NodeError) -> Command:
    """Node-level error handler of a worker node. A crashed or timed out worker becomes an error
    result, so the run degrades to the other workers instead of failing."""
    rec = RunRecorder()
    task = WorkerTask.model_validate(state["task"])
    rec.add(
        "error",
        f"worker_error:{task.worker}",
        ok=False,
        error=type(error.error).__name__,
        node=error.node,
    )
    message = (
        "The worker took too long."
        if type(error.error).__name__ == "NodeTimeoutError"
        else "The worker failed."
    )
    # The goto is needed: after a handler the node's own outgoing edge is not followed for a Send
    # task, so a run whose only worker failed would end without an answer.
    return Command(
        update={"results": [_error_result(task, message)], "trace": events(rec)},
        goto="aggregate",
    )


# ---------------------------------------------------------------------------------------------
# analytics
# ---------------------------------------------------------------------------------------------


def build_analytics(pipeline: AgentPipeline, options: GraphOptions):
    repairs = pipeline.config.spec_repairs

    @labelled("analytics")
    async def prepare(state: WorkerState, config: RunnableConfig) -> dict[str, Any]:
        ctx = ctx_from_config(config, state.get("wctx"))
        emit("step_started", node="analytics", task_id=state["task"]["task_id"])
        messages = await blocking(pipeline.analytics_messages, _task(state), ctx)
        return {"wmsgs": messages, "attempts": 0, "sql_attempts": 0, "t0": time.perf_counter()}

    @labelled("analytics")
    async def propose(state: WorkerState, config: RunnableConfig) -> dict[str, Any]:
        ctx = ctx_from_config(config, state.get("wctx"))
        rec = RunRecorder()
        result, error, reply = await blocking(
            pipeline.analytics_attempt, _task(state), ctx, rec, state["wmsgs"]
        )
        update: dict[str, Any] = {
            "attempts": state.get("attempts", 0) + 1,
            "werror": error,
            "wreply": reply,
            "trace": events(rec),
        }
        if result is not None:
            update["wresult"] = result.model_dump(mode="json")
        return update

    def after_propose(state: WorkerState) -> str:
        if state.get("wresult"):
            return "finish"
        if state.get("attempts", 0) <= repairs:
            return "repair"
        return "sql_draft" if pipeline.config.sql_fallback else "fail"

    @labelled("analytics")
    async def repair(state: WorkerState) -> dict[str, Any]:
        rec = RunRecorder()
        rec.retry("analytics_spec")
        messages = pipeline.repair_messages(state["wmsgs"], state["wreply"], state["werror"])
        return {"wmsgs": messages, "trace": events(rec)}

    @labelled("analytics")
    async def sql_draft(state: WorkerState) -> dict[str, Any]:
        rec = RunRecorder()
        task = _task(state)
        attempts = state.get("sql_attempts", 0)
        if attempts == 0:
            rec.add("fallback", "guarded_sql", reason=state.get("werror", "")[:200])
            messages = await blocking(pipeline.sql_messages, task)
        else:
            messages = state["smsgs"]
        sql, reply = await blocking(pipeline.sql_draft, rec, messages)
        update: dict[str, Any] = {
            "smsgs": messages,
            "sreply": reply,
            "sql_attempts": attempts + 1,
            "ssql": "",
            "serror": "",
        }
        try:
            update["ssql"] = check_sql(sql, pipeline.env)
        except ToolError as exc:
            update["serror"] = str(exc)
            rec.add("error", "sql_fallback:rejected", ok=False, error=str(exc)[:200])
        update["trace"] = events(rec)
        return update

    def after_sql_draft(state: WorkerState) -> str:
        if state.get("ssql"):
            return "sql_approval"
        return "sql_retry" if state.get("sql_attempts", 0) < SQL_ATTEMPTS else "fail"

    @labelled("analytics")
    async def sql_retry(state: WorkerState) -> dict[str, Any]:
        messages = pipeline.sql_rejection_messages(state["smsgs"], state["sreply"], state["serror"])
        return {"smsgs": messages}

    @labelled("analytics")
    async def sql_approval(state: WorkerState, config: RunnableConfig) -> Command:
        """Human in the loop: when approval is required, the run pauses with the sanitized
        statement until an admin approves or declines it."""
        if not option(config, "require_sql_approval", options.require_sql_approval):
            return Command(goto="sql_run")
        task = _task(state)
        decision = interrupt(
            {
                "type": "sql_approval",
                "task_id": task.task_id,
                "request": task.instruction,
                "sql": state["ssql"],
                "approver_role": "admin",
            }
        )
        approved = isinstance(decision, dict) and decision.get("approved") is True
        rec = RunRecorder()
        rec.add(
            "guard",
            "sql_approval",
            ok=approved,
            approver=str((decision or {}).get("approver", ""))
            if isinstance(decision, dict)
            else "",
        )
        if approved:
            return Command(update={"trace": events(rec)}, goto="sql_run")
        return Command(
            update={"serror": "The statement was not approved.", "trace": events(rec)}, goto="fail"
        )

    @labelled("analytics")
    async def sql_run(state: WorkerState, config: RunnableConfig) -> dict[str, Any]:
        ctx = ctx_from_config(config, state.get("wctx"))
        rec = RunRecorder()
        task = _task(state)
        try:
            result = await blocking(pipeline.sql_run, task, ctx, rec, state["ssql"])
            return {"wresult": result.model_dump(mode="json"), "trace": events(rec)}
        except ToolError as exc:
            rec.add("error", "sql_fallback:rejected", ok=False, error=str(exc)[:200])
            return {"serror": str(exc), "trace": events(rec)}

    def after_sql_run(state: WorkerState) -> str:
        return "finish" if state.get("wresult") else "fail"

    @labelled("analytics")
    async def fail(state: WorkerState) -> dict[str, Any]:
        message = state.get("serror") or state.get("werror") or "No valid query."
        return {"wresult": _error_result(_task(state), message)}

    graph = StateGraph(WorkerState)
    graph.add_node("prepare", prepare)
    graph.add_node("propose", propose)
    graph.add_node("repair", repair)
    graph.add_node("sql_draft", sql_draft)
    graph.add_node("sql_retry", sql_retry)
    graph.add_node("sql_approval", sql_approval, destinations=("sql_run", "fail"))
    graph.add_node("sql_run", sql_run)
    graph.add_node("fail", fail)
    graph.add_node("finish", _finish_factory("analytics"))
    graph.add_edge(START, "prepare")
    graph.add_edge("prepare", "propose")
    graph.add_conditional_edges(
        "propose",
        after_propose,
        {"finish": "finish", "repair": "repair", "sql_draft": "sql_draft", "fail": "fail"},
    )
    graph.add_edge("repair", "propose")
    graph.add_conditional_edges(
        "sql_draft",
        after_sql_draft,
        {"sql_approval": "sql_approval", "sql_retry": "sql_retry", "fail": "fail"},
    )
    graph.add_edge("sql_retry", "sql_draft")
    graph.add_conditional_edges("sql_run", after_sql_run, {"finish": "finish", "fail": "fail"})
    graph.add_edge("fail", "finish")
    graph.add_edge("finish", END)
    return graph.compile(name="analytics")


# ---------------------------------------------------------------------------------------------
# reviews
# ---------------------------------------------------------------------------------------------


def build_reviews(pipeline: AgentPipeline, options: GraphOptions):
    @labelled("reviews")
    async def retrieve(state: WorkerState, config: RunnableConfig) -> dict[str, Any]:
        ctx = ctx_from_config(config, state.get("wctx"))
        emit("step_started", node="reviews", task_id=state["task"]["task_id"])
        rec = RunRecorder()
        task = _task(state)
        update: dict[str, Any] = {"t0": time.perf_counter()}
        try:
            evidence = await blocking(pipeline.reviews_retrieve, task, ctx, rec)
            update["evidence"] = evidence.model_dump(mode="json")
        except ToolError as exc:
            rec.add("error", "tool_error:reviews", ok=False, error=str(exc))
            update["wresult"] = _error_result(task, str(exc))
        update["trace"] = events(rec)
        return update

    def after_retrieve(state: WorkerState) -> str:
        return "finish" if state.get("wresult") else "summarize"

    @labelled("reviews")
    async def summarize(state: WorkerState) -> dict[str, Any]:
        rec = RunRecorder()
        evidence = ReviewEvidence.model_validate(state["evidence"])
        plan = SupervisorPlan.model_validate(state["wplan"])
        result = await blocking(pipeline.reviews_summarize, _task(state), plan, evidence, rec)
        return {"wresult": result.model_dump(mode="json"), "trace": events(rec)}

    graph = StateGraph(WorkerState)
    graph.add_node("retrieve", retrieve)
    graph.add_node("summarize", summarize)
    graph.add_node("finish", _finish_factory("reviews"))
    graph.add_edge(START, "retrieve")
    graph.add_conditional_edges(
        "retrieve", after_retrieve, {"summarize": "summarize", "finish": "finish"}
    )
    graph.add_edge("summarize", "finish")
    graph.add_edge("finish", END)
    return graph.compile(name="reviews")


# ---------------------------------------------------------------------------------------------
# forecast
# ---------------------------------------------------------------------------------------------


def build_forecast(pipeline: AgentPipeline, options: GraphOptions):
    @labelled("forecast")
    async def forecast(state: WorkerState, config: RunnableConfig) -> dict[str, Any]:
        ctx = ctx_from_config(config, state.get("wctx"))
        emit("step_started", node="forecast", task_id=state["task"]["task_id"])
        rec = RunRecorder()
        plan = SupervisorPlan.model_validate(state["wplan"])
        started = time.perf_counter()
        result = await blocking(pipeline.run_task, _task(state), plan, ctx, rec)
        return {
            "wresult": result.model_dump(mode="json"),
            "trace": events(rec),
            "t0": started,
        }

    graph = StateGraph(WorkerState)
    graph.add_node("forecast", forecast)
    # run_task already records the worker event, so there is no separate finish node here.
    graph.add_node("collect", _collect)
    graph.add_edge(START, "forecast")
    graph.add_edge("forecast", "collect")
    graph.add_edge("collect", END)
    return graph.compile(name="forecast")


async def _collect(state: WorkerState) -> dict[str, Any]:
    return {"results": [state["wresult"]]}
