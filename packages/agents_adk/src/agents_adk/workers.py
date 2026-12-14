"""Worker agents. Each worker is an ADK `LlmAgent` that runs as a single-turn node with at most
four tools: the model chooses the tool and its arguments (native tool calling), ADK validates
the arguments, and callbacks guard and audit every model and tool call.

The tools are closures over the caller identity and the task, so a model cannot choose either.
Each tool stores its structured result in the session state under a key of the run and task:
state is event sourced, so the result survives a pause for human approval and a resume in another
process, which an in-memory side channel would not."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from agent_core.guards import untrusted
from agent_core.llm import format_validation_error
from agent_core.pipeline import AgentPipeline
from agent_core.prompt_store import load_prompt
from agent_core.recorder import RunRecorder
from agent_core.schemas import (
    Citation,
    RunContext,
    SupervisorPlan,
    WorkerResult,
    WorkerTask,
)
from agent_core.semantic import MetricQuerySpec
from agent_core.tools import (
    ReviewFilters,
    ToolError,
    check_sql,
    get_review_stats,
    get_review_topics,
    list_metrics,
    run_guarded_sql,
    run_metric_query,
    search_reviews,
)
from agent_core.toolspecs import ARG_MODELS
from google.adk.agents import LlmAgent
from google.adk.models.llm_response import LlmResponse
from google.adk.tools import FunctionTool, ToolContext
from google.genai import types
from pydantic import ValidationError

from .settings import AdkOptions
from .trace import APPROVAL_PENDING

STATE_RESULT = "w"  # w:<run_id>:<task_id>
STATE_EVIDENCE = "ev"  # ev:<run_id>:<task_id>:<part>
AUDIT = "audit"  # appended to a per-run audit list in state


def result_key(run_id: str, task_id: str) -> str:
    return f"{STATE_RESULT}:{run_id}:{task_id}"


def evidence_key(run_id: str, task_id: str, part: str) -> str:
    return f"{STATE_EVIDENCE}:{run_id}:{task_id}:{part}"


def _audit(tool_context: ToolContext, run_id: str, event: dict[str, Any]) -> None:
    key = f"{AUDIT}:{run_id}"
    tool_context.state[key] = [*(tool_context.state.get(key) or []), event][-50:]


@dataclass
class WorkerKit:
    """What one worker run needs. Built per task by the dispatcher."""

    pipeline: AgentPipeline
    options: AdkOptions
    model: Any
    ctx: RunContext
    task: WorkerTask
    plan: SupervisorPlan


# ---------------------------------------------------------------------------------------------
# Callbacks (guardrails, step cap, audit)
# ---------------------------------------------------------------------------------------------


def _step_cap_callback(cap: int, agent_name: str):
    """before_model_callback: ends the tool-calling loop after `cap` model calls."""

    def before_model(callback_context, llm_request):  # noqa: ANN001, ANN202
        key = f"temp:calls:{agent_name}"
        calls = int(callback_context.state.get(key) or 0)
        callback_context.state[key] = calls + 1
        if calls >= cap:
            return LlmResponse(
                content=types.Content(role="model", parts=[types.Part(text="Step limit reached.")])
            )
        return None

    return before_model


def _approval_gate(tool_context: ToolContext, sql: str) -> dict[str, Any] | None:
    """Human in the loop. The first call asks for a confirmation that carries the sanitized
    statement; ADK pauses the run, and when a person answers it runs the call again with the
    answer in `tool_context.tool_confirmation`. (FunctionTool's own require_confirmation would
    show the approver the statement as the model wrote it, not the sanitized one.)"""
    confirmation = tool_context.tool_confirmation
    if confirmation is None:
        tool_context.request_confirmation(
            hint="Approve or reject this database query.",
            payload={"type": "sql_approval", "sql": sql, "approver_role": "admin"},
        )
        tool_context.actions.skip_summarization = True
        return {"error": APPROVAL_PENDING}
    if not confirmation.confirmed:
        return {"error": "This tool call was rejected."}
    return None


def _tool_guard_callback(kit: WorkerKit):
    """before_tool_callback: identity check, argument sanity, SQL guard and audit. Returning a
    dict skips the tool and hands the dict to the model as the tool result."""

    def before_tool(tool, args, tool_context):  # noqa: ANN001, ANN202
        _audit(tool_context, kit.ctx.run_id, {"tool": tool.name, "task": kit.task.task_id})
        claimed = tool_context.state.get("temp:identity")
        if claimed and (claimed.get("role"), claimed.get("seller_id")) != (
            kit.ctx.role,
            kit.ctx.seller_id,
        ):
            return {"error": "The identity of the run does not match the session."}
        model = ARG_MODELS.get(tool.name)
        if model is not None:  # arguments the model got wrong go back to it as a tool result
            try:
                model.model_validate({k: v for k, v in args.items() if v is not None})
            except ValidationError as exc:
                return {"error": f"Invalid arguments: {format_validation_error(exc)}"}
        if tool.name == "run_guarded_sql":
            try:
                args["sql"] = check_sql(str(args.get("sql", "")), kit.pipeline.env)
            except ToolError as exc:
                return {"error": str(exc)}
            if kit.options.require_sql_approval:
                return _approval_gate(tool_context, args["sql"])
        return None

    return before_tool


# ---------------------------------------------------------------------------------------------
# Tools
# ---------------------------------------------------------------------------------------------


def _store(tool_context: ToolContext, kit: WorkerKit, result: WorkerResult) -> None:
    tool_context.state[result_key(kit.ctx.run_id, kit.task.task_id)] = result.model_dump(
        mode="json"
    )


def _brief(rows: list[dict[str, Any]], limit: int = 20) -> list[dict[str, Any]]:
    return rows[:limit]


def analytics_tools(kit: WorkerKit) -> list[Any]:
    ctx, env, task = kit.ctx, kit.pipeline.env, kit.task

    def list_metrics_tool() -> dict:
        """List every metric with its meaning and the dimensions it supports."""
        try:
            return {
                "metrics": [
                    {"name": e.name, "description": e.description, "dimensions": e.dimensions}
                    for e in list_metrics(ctx, env)
                ]
            }
        except ToolError as exc:
            return {"error": str(exc)}

    list_metrics_tool.__name__ = "list_metrics"

    def run_metric_query_tool(spec: MetricQuerySpec, tool_context: ToolContext) -> dict:
        """Run a structured metric query. Use metric and dimension names from the catalog."""
        rec = RunRecorder()
        spec = kit.pipeline._apply_slots(spec, task.slots, rec)  # noqa: SLF001
        try:
            result = run_metric_query(ctx, spec, env)
        except ToolError as exc:
            return {"error": str(exc)}
        wr = kit.pipeline._analytics_result(task, result.rows, spec, "spec")  # noqa: SLF001
        _store(tool_context, kit, wr)
        return {"rows": _brief(result.rows), "row_count": result.row_count}

    run_metric_query_tool.__name__ = "run_metric_query"

    def run_guarded_sql_tool(sql: str, tool_context: ToolContext) -> dict:
        """Fallback only: run one SELECT over the analytics views when no metric query fits."""
        try:
            result = run_guarded_sql(ctx, sql, env)
        except ToolError as exc:
            return {"error": str(exc)}
        wr = kit.pipeline._analytics_result(task, result.rows, None, "sql")  # noqa: SLF001
        _store(tool_context, kit, wr)
        return {"rows": _brief(result.rows), "row_count": result.row_count}

    run_guarded_sql_tool.__name__ = "run_guarded_sql"

    return [
        FunctionTool(list_metrics_tool),
        FunctionTool(run_metric_query_tool),
        FunctionTool(run_guarded_sql_tool),
    ]


def review_tools(kit: WorkerKit) -> list[Any]:
    ctx, env, task = kit.ctx, kit.pipeline.env, kit.task

    def _filters(filters: ReviewFilters | None) -> ReviewFilters:
        # Values fixed by the plan win over the arguments the model chose.
        f = filters or ReviewFilters()
        return f.model_copy(
            update={
                "state": task.slots.state or f.state,
                "category": task.slots.category or f.category,
                "date_from": task.slots.date_from or f.date_from,
                "date_to": task.slots.date_to or f.date_to,
            }
        )

    def search_reviews_tool(
        query: str, tool_context: ToolContext, filters: ReviewFilters | None = None, limit: int = 5
    ) -> dict:
        """Search written reviews with Portuguese search terms (use ' or ' between terms)."""
        try:
            found = search_reviews(ctx, query, _filters(filters), min(max(limit, 1), 10), env)
        except ToolError as exc:
            return {"error": str(exc)}
        tool_context.state[evidence_key(ctx.run_id, task.task_id, "citations")] = [
            c.model_dump(mode="json") for c in found.citations
        ]
        return {
            "reviews": [
                {"review": untrusted(c.excerpt, c.review_id), "score": c.score}
                for c in found.citations
            ]
        }

    search_reviews_tool.__name__ = "search_reviews"

    def get_review_topics_tool(
        tool_context: ToolContext, filters: ReviewFilters | None = None, limit: int = 5
    ) -> dict:
        """The most common review topics for the filters."""
        try:
            topics = get_review_topics(ctx, _filters(filters), min(max(limit, 1), 20), env)
        except ToolError as exc:
            return {"error": str(exc)}
        tool_context.state[evidence_key(ctx.run_id, task.task_id, "topics")] = [
            t.model_dump(mode="json") for t in topics
        ]
        return {"topics": [t.model_dump(mode="json") for t in topics]}

    get_review_topics_tool.__name__ = "get_review_topics"

    def get_review_stats_tool(
        tool_context: ToolContext, filters: ReviewFilters | None = None
    ) -> dict:
        """Review counts, average score and sentiment shares for the filters."""
        try:
            stats = get_review_stats(ctx, _filters(filters), env)
        except ToolError as exc:
            return {"error": str(exc)}
        tool_context.state[evidence_key(ctx.run_id, task.task_id, "stats")] = stats.model_dump(
            mode="json"
        )
        return stats.model_dump(mode="json")

    get_review_stats_tool.__name__ = "get_review_stats"

    return [
        FunctionTool(search_reviews_tool),
        FunctionTool(get_review_topics_tool),
        FunctionTool(get_review_stats_tool),
    ]


def forecast_tools(kit: WorkerKit) -> list[Any]:
    ctx, task = kit.ctx, kit.task

    def forecast_revenue_tool(
        tool_context: ToolContext,
        metric: str = "gmv",
        horizon_months: int = 3,
        filters: dict[str, list[str]] | None = None,
    ) -> dict:
        """Forecast a monthly metric (gmv, net_revenue or orders) for the next months."""
        rec = RunRecorder()
        result = kit.pipeline.forecast_with(
            task,
            kit.plan,
            ctx,
            rec,
            metric=metric,
            horizon=max(1, min(int(horizon_months), 12)),
            filters=filters,
        )
        _store(tool_context, kit, result)
        if result.status == "error":
            return {"error": result.error or "The forecast failed."}
        return {"forecast": _brief(result.rows, 12), "facts": [f.name for f in result.facts][:12]}

    forecast_revenue_tool.__name__ = "forecast_revenue"
    return [FunctionTool(forecast_revenue_tool)]


# ---------------------------------------------------------------------------------------------
# Agents
# ---------------------------------------------------------------------------------------------


def worker_instruction(kit: WorkerKit):
    """Instruction provider (a callable, so ADK does not treat braces as state templates)."""

    def provide(_: Any) -> str:
        text = load_prompt("tool_selection").render(
            instruction=kit.task.instruction,
            slots=json.dumps(kit.task.slots.model_dump(mode="json", exclude_defaults=True)),
        )
        if kit.task.worker == "analytics":
            metrics, dims = kit.pipeline._catalog_text(kit.ctx)  # noqa: SLF001
            text += f"\n\nMetrics:\n{metrics}\nDimensions: {dims}\nUse run_metric_query first."
        elif kit.task.worker == "reviews":
            text += (
                "\n\nCall get_review_stats, search_reviews (Portuguese terms) and "
                "get_review_topics once each."
            )
        return text

    return provide


def build_worker_agent(kit: WorkerKit) -> LlmAgent:
    tools = {"analytics": analytics_tools, "reviews": review_tools, "forecast": forecast_tools}[
        kit.task.worker
    ](kit)
    name = f"{kit.task.worker}_{kit.task.task_id}"
    return LlmAgent(
        name=name,
        description=f"{kit.task.worker} worker",
        model=kit.model,
        instruction=worker_instruction(kit),
        tools=tools,
        mode="single_turn",
        include_contents="default",
        before_model_callback=_step_cap_callback(kit.options.max_worker_model_calls, name),
        before_tool_callback=_tool_guard_callback(kit),
    )


# Reviews: a second agent writes the grounded summary from the evidence ----------------------


def build_review_summary_agent(
    kit: WorkerKit, instruction_text: str, output_schema: type
) -> LlmAgent:
    return LlmAgent(
        name=f"review_summary_{kit.task.task_id}",
        model=kit.model,
        instruction=lambda _: instruction_text,
        output_schema=output_schema,
        mode="single_turn",
    )


def citations_from_state(state: Any, run_id: str, task_id: str) -> list[Citation]:
    raw = state.get(evidence_key(run_id, task_id, "citations")) or []
    return [Citation.model_validate(c) for c in raw]
