"""The parent graph.

    guardrail -> understand -> route --Send--> analytics | reviews | forecast --> aggregate
                                  |--> refuse                                       |
                                  '--> clarify (interrupt, then back to guardrail)  v
                                                                       compose -> verify -> END
    Mode B replaces `understand` and `route` with `dynamic_supervisor`, which delegates in a
    bounded tool-calling loop and then continues at `aggregate`.

LangGraph 1.2 features used on purpose (see docs/LANGGRAPH.md for the notes on each):
  * add_node(timeout=TimeoutPolicy(...)): per attempt wall-clock limits on every model node.
  * add_node(retry_policy=RetryPolicy(...)): retries of tool nodes on transient database errors.
  * add_node(error_handler=...): node level fallbacks (embedding router, degraded workers).
  * Send: parallel fan-out to the workers.
  * interrupt() and Command(resume=...): clarification and approval of free-form SQL.
  * subgraphs: one compiled StateGraph per worker, each with a bounded loop.
  * stream modes updates and custom: live node updates and progress events."""

from __future__ import annotations

import copy
import time
import uuid
from dataclasses import replace
from typing import Any

import psycopg
from agent_core import composer
from agent_core.guards import check_input, detect_language
from agent_core.llm import LLMError
from agent_core.pipeline import AgentPipeline
from agent_core.prompt_store import load_prompt
from agent_core.recorder import RunRecorder
from agent_core.router import extract_slots
from agent_core.schemas import (
    FinalAnswer,
    SupervisorPlan,
    WorkerResult,
    WorkerTask,
)
from langchain_core.runnables import RunnableConfig
from langgraph.errors import NodeError
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, Overwrite, RetryPolicy, Send, TimeoutPolicy, interrupt

from .common import blocking, ctx_from_config, emit, events, labelled, option
from .settings import GraphOptions
from .state import GraphState
from .workers import (
    build_analytics,
    build_forecast,
    build_reviews,
    worker_error_handler,
)

WORKERS = ("analytics", "reviews", "forecast")
HANDOFF_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": f"delegate_{worker}",
            "description": description,
            "parameters": {
                "type": "object",
                "properties": {
                    "instruction": {
                        "type": "string",
                        "description": "The complete sub-question with dates and filters.",
                    }
                },
                "required": ["instruction"],
            },
        },
    }
    for worker, description in (
        ("analytics", "Answer a numeric question about orders, revenue, delivery or customers."),
        ("reviews", "Summarize what customers write in reviews."),
        ("forecast", "Project revenue or orders for the next months."),
    )
]


def _transient(exc: Exception) -> bool:
    return isinstance(exc, psycopg.OperationalError)


def _timeout(seconds: float) -> TimeoutPolicy:
    return TimeoutPolicy(run_timeout=seconds)


def build_graph(pipeline: AgentPipeline, options: GraphOptions | None = None) -> StateGraph:
    options = options or GraphOptions()
    retry = RetryPolicy(
        initial_interval=options.retry_initial_interval,
        max_attempts=options.retry_attempts,
        retry_on=_transient,
    )

    # -- guardrail ------------------------------------------------------------------------------
    @labelled("guardrail")
    async def guardrail(state: GraphState, config: RunnableConfig) -> dict[str, Any]:
        ctx = ctx_from_config(config)
        emit("step_started", node="guardrail")
        continuing = bool(state.get("continuing"))
        question = state["question"]
        rec = RunRecorder()
        guard = check_input(question, ctx.role)
        rec.add(
            "guard",
            "input_guard",
            ok=guard.allowed,
            category=guard.category,
            flags=",".join(guard.flags),
        )
        update: dict[str, Any] = {
            "identity": ctx.model_dump(mode="json"),
            "guard": {
                "allowed": guard.allowed,
                "category": guard.category,
                "reason": guard.reason,
            },
            "effective_question": guard.text if guard.allowed else question,
            "results": Overwrite([]),
            "trace": events(rec) if continuing else Overwrite(events(rec)),
            "plan": None,
            "plan_source": "",
            "draft": None,
            "answer": None,
            "verified": True,
            "facts": [],
            "continuing": False,
            "clarifications": state.get("clarifications", 0) if continuing else 0,
            "messages": [{"role": "user", "content": question}],
        }
        if not guard.allowed:
            language = detect_language(question)
            answer = composer.refusal_answer(language, guard.reason or "request refused")
            update["answer"] = answer.model_dump(mode="json")
            update["plan_source"] = "guard"
        return update

    def after_guard(state: GraphState) -> str:
        if not state["guard"]["allowed"]:
            return "end"
        return "dynamic_supervisor" if state.get("mode") == "B" else "understand"

    # -- understand (Mode A) --------------------------------------------------------------------
    @labelled("understand")
    async def understand(state: GraphState, config: RunnableConfig) -> dict[str, Any]:
        ctx = ctx_from_config(config, state.get("identity"))
        emit("step_started", node="understand")
        rec = RunRecorder()
        question = state["effective_question"]
        try:
            plan = await blocking(pipeline.plan_with_llm, question, ctx, rec)
            source = "llm"
        except LLMError as exc:  # the model did not produce a valid plan after its repairs
            plan = await blocking(pipeline.plan_fallback, question, rec, str(exc))
            source = "fallback_router"
        return {"plan": plan.model_dump(mode="json"), "plan_source": source, "trace": events(rec)}

    @labelled("understand")
    def understand_error(state: GraphState, error: NodeError) -> Command:
        """Handler for what the node did not catch itself: a timeout or a crash. It falls back
        to the embedding router, so the run still gets a plan."""
        rec = RunRecorder()
        rec.add("error", "understand:failed", ok=False, error=type(error.error).__name__)
        plan = pipeline.plan_fallback(
            state["effective_question"], rec, f"{type(error.error).__name__} in understand"
        )
        dumped = plan.model_dump(mode="json")
        # A handler's Command does not run the node's conditional edges (static edges are
        # followed), so the handler routes itself with the same function.
        return Command(
            update={"plan": dumped, "plan_source": "fallback_router", "trace": events(rec)},
            goto=route({**state, "plan": dumped}),
        )

    # -- route ----------------------------------------------------------------------------------
    def route(state: GraphState) -> list[Send] | str:
        plan = SupervisorPlan.model_validate(state["plan"])
        if plan.action == "refuse":
            return "refuse"
        if plan.action == "clarify":
            return "clarify"
        return [
            Send(
                task.worker,
                {
                    "task": task.model_dump(mode="json"),
                    "wplan": state["plan"],
                    "wctx": state["identity"],
                },
            )
            for task in plan.tasks
        ]

    @labelled("refuse")
    async def refuse(state: GraphState) -> dict[str, Any]:
        plan = SupervisorPlan.model_validate(state["plan"])
        answer = composer.refusal_answer(plan.language, plan.refusal_reason or "")
        return {"answer": answer.model_dump(mode="json")}

    @labelled("clarify")
    async def clarify(state: GraphState, config: RunnableConfig) -> Command:
        """Human in the loop: ask the clarification question through interrupt() and, with the
        reply, start the run again at the guardrail. One round only."""
        plan = SupervisorPlan.model_validate(state["plan"])
        question = plan.clarification_question or ""
        if (
            option(config, "interactive", options.interactive)
            and state.get("clarifications", 0) < 1
        ):
            reply = interrupt({"type": "clarification", "question": question})
            reply_text = str(reply)[:500]
            return Command(
                update={
                    "question": f"{state['question']}\nClarification: {reply_text}",
                    "clarifications": state.get("clarifications", 0) + 1,
                    "continuing": True,
                },
                goto="guardrail",
            )
        answer = composer.clarify_answer(plan.language, question)
        return Command(update={"answer": answer.model_dump(mode="json")}, goto=END)

    # -- Mode B: dynamic supervisor -------------------------------------------------------------
    @labelled("dynamic_supervisor")
    async def dynamic_supervisor(state: GraphState, config: RunnableConfig) -> Command:
        """The supervisor model chooses the workers itself through handoff tools, in a bounded
        loop. Without any delegation it falls back to the router, like Mode A."""
        ctx = ctx_from_config(config, state.get("identity"))
        emit("step_started", node="dynamic_supervisor")
        rec = RunRecorder()
        question = state["effective_question"]
        language = detect_language(question)
        worker_pipeline = pipeline
        if option(config, "require_sql_approval", options.require_sql_approval):
            # Mode B runs workers inline, where there is no interrupt point, so free-form SQL
            # stays disabled instead of running without approval.
            worker_pipeline = copy.copy(pipeline)
            worker_pipeline.config = replace(pipeline.config, sql_fallback=False)
        start, end = await blocking(pipeline._data_period, ctx)  # noqa: SLF001
        system = load_prompt("supervisor_dynamic").render(
            data_start=start, data_end=end, today=time.strftime("%Y-%m-%d")
        )
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": system},
            {"role": "user", "content": question},
        ]
        tasks: list[WorkerTask] = []
        results: list[WorkerResult] = []
        for _ in range(options.max_supervisor_steps):
            response = await blocking(
                pipeline.llm.chat,
                messages,
                max_tokens=pipeline.config.max_tokens,
                tools=HANDOFF_TOOLS,
                thinking=pipeline.config.thinking,
            )
            rec.add(
                "llm",
                "supervisor_dynamic",
                duration_ms=response.latency_ms,
                tokens_in=response.tokens_in,
                tokens_out=response.tokens_out,
            )
            if not response.tool_calls or len(tasks) >= options.max_delegations:
                break
            calls = [
                {
                    "id": f"call_{len(tasks) + i}",
                    "type": "function",
                    "function": {"name": c.name, "arguments": c.arguments},
                }
                for i, c in enumerate(response.tool_calls)
            ]
            messages.append({"role": "assistant", "content": response.text, "tool_calls": calls})
            for call, wire in zip(response.tool_calls, calls, strict=True):
                worker = call.name.removeprefix("delegate_")
                note = "Not executed."
                try:
                    instruction = str(call.parsed()["instruction"]).strip()[:480]
                    if (
                        worker not in WORKERS
                        or len(instruction) < 3
                        or len(tasks) >= options.max_delegations
                    ):
                        raise ValueError("unknown worker, empty instruction or too many calls")
                    task = WorkerTask(
                        task_id=f"t{len(tasks) + 1}",
                        worker=worker,  # type: ignore[arg-type]
                        instruction=instruction,
                        slots=extract_slots(instruction, pipeline.categories),
                    )
                    provisional = SupervisorPlan(
                        action="answer",
                        language=language,
                        rephrased_query=question[:480],
                        tasks=[task],
                    )
                    emit("step_started", node=worker, task_id=task.task_id)
                    result = await blocking(worker_pipeline.run_task, task, provisional, ctx, rec)
                    tasks.append(task)
                    results.append(result)
                    note = f"{result.status}: {result.summary[:200] or result.error or ''}"
                except (ValueError, KeyError) as exc:
                    rec.add("error", "handoff:invalid", ok=False, error=str(exc)[:200])
                messages.append({"role": "tool", "tool_call_id": wire["id"], "content": note})
        if not tasks:
            plan = await blocking(pipeline.plan_fallback, question, rec, "no delegation")
            update: dict[str, Any] = {
                "plan": plan.model_dump(mode="json"),
                "plan_source": "fallback_router",
                "trace": events(rec),
            }
            if plan.action != "answer":
                return Command(
                    update=update, goto=plan.action if plan.action == "refuse" else "clarify"
                )
            for task in plan.tasks:
                results.append(await blocking(worker_pipeline.run_task, task, plan, ctx, rec))
            tasks = list(plan.tasks)
        else:
            plan = SupervisorPlan(
                action="answer", language=language, rephrased_query=question[:480], tasks=tasks
            )
            update = {
                "plan": plan.model_dump(mode="json"),
                "plan_source": "llm",
                "trace": events(rec),
            }
        update["results"] = [r.model_dump(mode="json") for r in results]
        return Command(update=update, goto="aggregate")

    # -- aggregate, compose, verify -------------------------------------------------------------
    @labelled("aggregate")
    async def aggregate(state: GraphState) -> dict[str, Any]:
        """The join after the parallel workers. Orders the results by task and records how many
        workers succeeded, which is what degradation looks like in the trace."""
        rec = RunRecorder()
        ordered = sorted(state.get("results", []), key=lambda r: r["task_id"])
        statuses = [r["status"] for r in ordered]
        rec.add(
            "worker",
            "aggregate",
            ok=any(s != "error" for s in statuses),
            statuses=",".join(statuses),
        )
        return {"results": Overwrite(ordered), "trace": events(rec)}

    @labelled("compose")
    async def compose(state: GraphState, config: RunnableConfig) -> dict[str, Any]:
        ctx = ctx_from_config(config, state.get("identity"))
        emit("step_started", node="compose")
        rec = RunRecorder()
        plan = SupervisorPlan.model_validate(state["plan"])
        results = [WorkerResult.model_validate(r) for r in state["results"]]
        answer, facts, citations = await blocking(
            pipeline.compose_draft, state["effective_question"], plan, results, ctx, rec
        )
        draft = {
            "answer": answer.model_dump(mode="json"),
            "facts": [f.model_dump(mode="json") for f in facts],
            "citations": [c.model_dump(mode="json") for c in citations],
        }
        return {"draft": draft, "trace": events(rec)}

    @labelled("verify")
    async def verify(state: GraphState) -> dict[str, Any]:
        from agent_core.schemas import Citation, Fact

        emit("step_started", node="verify")
        rec = RunRecorder()
        plan = SupervisorPlan.model_validate(state["plan"])
        results = [WorkerResult.model_validate(r) for r in state["results"]]
        draft = state["draft"] or {}
        answer, verified, facts = await blocking(
            pipeline.verify_final,
            state["effective_question"],
            plan,
            results,
            FinalAnswer.model_validate(draft["answer"]),
            [Fact.model_validate(f) for f in draft["facts"]],
            [Citation.model_validate(c) for c in draft["citations"]],
            rec,
        )
        return {
            "answer": answer.model_dump(mode="json"),
            "verified": verified,
            "facts": [f.model_dump(mode="json") for f in facts],
            "messages": [{"role": "assistant", "content": answer.markdown}],
            "trace": events(rec),
        }

    @labelled("late_error")
    def late_error(state: GraphState, error: NodeError) -> Command:
        """Compose or verify failed: the run ends with the safe message, never a raw error."""
        language = (state.get("plan") or {}).get("language", "en")
        rec = RunRecorder()
        rec.add("error", f"{error.node}:failed", ok=False, error=type(error.error).__name__)
        rec.add("fallback", "safe_answer", reason=f"{error.node} failed")
        safe = FinalAnswer(
            language=language,
            status="failed",
            markdown=composer.TEXT[language]["failed"],
        )
        return Command(
            update={
                "answer": safe.model_dump(mode="json"),
                "verified": False,
                "trace": events(rec),
            },
            goto=END,
        )

    # -- assemble -------------------------------------------------------------------------------
    graph = StateGraph(GraphState)
    t = options.timeouts
    graph.add_node("guardrail", guardrail, timeout=_timeout(t["guardrail"]))
    graph.add_node(
        "understand",
        understand,
        timeout=_timeout(t["understand"]),
        error_handler=understand_error,
    )
    graph.add_node("refuse", refuse)
    graph.add_node("clarify", clarify, destinations=("guardrail", END))
    graph.add_node(
        "dynamic_supervisor",
        dynamic_supervisor,
        timeout=_timeout(t["dynamic_supervisor"]),
        destinations=("aggregate", "refuse", "clarify"),
    )
    graph.add_node(
        "analytics",
        build_analytics(pipeline, options),
        timeout=_timeout(t["worker"]),
        retry_policy=retry,
        error_handler=worker_error_handler,
    )
    graph.add_node(
        "reviews",
        build_reviews(pipeline, options),
        timeout=_timeout(t["worker"]),
        retry_policy=retry,
        error_handler=worker_error_handler,
    )
    graph.add_node(
        "forecast",
        build_forecast(pipeline, options),
        timeout=_timeout(t["worker"]),
        retry_policy=retry,
        error_handler=worker_error_handler,
    )
    graph.add_node("aggregate", aggregate)
    graph.add_node("compose", compose, timeout=_timeout(t["compose"]), error_handler=late_error)
    graph.add_node("verify", verify, timeout=_timeout(t["verify"]), error_handler=late_error)

    graph.add_edge(START, "guardrail")
    graph.add_conditional_edges(
        "guardrail",
        after_guard,
        {"end": END, "understand": "understand", "dynamic_supervisor": "dynamic_supervisor"},
    )
    graph.add_conditional_edges(
        "understand", route, ["refuse", "clarify", "analytics", "reviews", "forecast"]
    )
    graph.add_edge("refuse", END)
    for worker in WORKERS:
        graph.add_edge(worker, "aggregate")
    graph.add_edge("aggregate", "compose")
    graph.add_edge("compose", "verify")
    graph.add_edge("verify", END)
    return graph


def new_thread_id() -> str:
    return uuid.uuid4().hex
