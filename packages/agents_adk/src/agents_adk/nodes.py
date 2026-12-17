"""Workflow nodes: function nodes (guardrail, refuse, clarify, compose, verify), a node that runs
the supervisor agent with repair and a router fallback, and a node that fans out to the worker
agents. All of them pass one JSON "envelope" along the edges, so the whole run is event sourced:
the node outputs in the session are the state of the run."""

from __future__ import annotations

import asyncio
import json
import time
from dataclasses import replace
from typing import Any

from agent_core import composer
from agent_core.guards import check_input, detect_language
from agent_core.pipeline import AgentPipeline, ReviewEvidence, ReviewSummary, plan_detail
from agent_core.prompt_store import load_prompt
from agent_core.recorder import RunRecorder
from agent_core.schemas import (
    Citation,
    Fact,
    FinalAnswer,
    RunContext,
    SupervisorPlan,
    WorkerResult,
    WorkerTask,
)
from agent_core.tools import ReviewStats, TopicSummary
from google.adk.agents import LlmAgent
from google.adk.agents.context import Context
from google.adk.events.event import Event
from google.adk.events.request_input import RequestInput
from google.adk.workflow import BaseNode, node
from google.adk.workflow._errors import NodeInterruptedError, NodeTimeoutError
from google.genai import types

from .settings import AdkOptions
from .workers import (
    WorkerKit,
    build_review_summary_agent,
    build_worker_agent,
    evidence_key,
    result_key,
)

CLARIFY_INTERRUPT = "clarification"


# ---------------------------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------------------------


def root_cause(exc: BaseException) -> BaseException:
    """ADK wraps the error of a failed dynamic node in DynamicNodeFailError (attribute `error`)."""
    while isinstance(getattr(exc, "error", None), BaseException):
        exc = exc.error
    return exc


def trace_of(rec: RunRecorder) -> dict[str, Any]:
    """Custom metadata that carries the shared trace events on an ADK event."""
    return {"trace": [e.model_dump(mode="json") for e in rec.events]}


def text_of(node_input: Any) -> str:
    if isinstance(node_input, types.Content):
        return "\n".join(p.text for p in node_input.parts or [] if p.text).strip()
    if isinstance(node_input, dict):
        return str(node_input.get("question", ""))
    return str(node_input or "")


def identity_of(ctx: Context) -> RunContext:
    """The caller identity. It is set in the session state by the trusted entry point for each
    invocation (state key temp:identity); a message cannot write state."""
    raw = ctx.state.get("temp:identity")
    if raw is None:
        raise PermissionError("the run has no identity")
    return RunContext.model_validate(raw)


def final_event(envelope: dict[str, Any], rec: RunRecorder, route: str | None = None) -> Event:
    """The event that ends a run: the answer as model content (what `adk web` and the eval
    tooling display) plus the envelope as output."""
    answer = FinalAnswer.model_validate(envelope["answer"])
    return Event(
        content=types.Content(role="model", parts=[types.Part(text=answer.markdown)]),
        output=envelope,
        custom_metadata=trace_of(rec),
        route=route,
    )


# ---------------------------------------------------------------------------------------------
# guardrail
# ---------------------------------------------------------------------------------------------


def make_guardrail(default_identity: dict[str, Any] | None = None):
    async def guardrail_node(ctx: Context, node_input: Any) -> Event:
        if default_identity and ctx.state.get("temp:identity") is None:
            ctx.state["temp:identity"] = default_identity
        return await guardrail(ctx, node_input)

    return guardrail_node


async def guardrail(ctx: Context, node_input: Any) -> Event:
    """Input guard in code. Starts a run: the entry node, and the node a clarification reply
    comes back to."""
    run_ctx = identity_of(ctx)
    previous = node_input if isinstance(node_input, dict) else {}
    question = text_of(node_input)
    rec = RunRecorder()
    guard = check_input(question, run_ctx.role)
    rec.add(
        "guard",
        "input_guard",
        ok=guard.allowed,
        category=guard.category,
        flags=",".join(guard.flags),
    )
    envelope: dict[str, Any] = {
        "question": question,
        "effective": guard.text if guard.allowed else question,
        "identity": {"role": run_ctx.role, "seller_id": run_ctx.seller_id},
        "guard": {"allowed": guard.allowed, "category": guard.category, "reason": guard.reason},
        "clarifications": previous.get("clarifications", 0),
        "plan": None,
        "source": "",
        "results": [],
        "answer": None,
        "verified": True,
        "facts": [],
    }
    if not guard.allowed:
        answer = composer.refusal_answer(
            detect_language(question), guard.reason or "request refused"
        )
        envelope.update(answer=answer.model_dump(mode="json"), source="guard")
        return final_event(envelope, rec, route="blocked")
    return Event(output=envelope, custom_metadata=trace_of(rec), route="ok")


# ---------------------------------------------------------------------------------------------
# understand
# ---------------------------------------------------------------------------------------------


class Understand(BaseNode):
    """Runs the supervisor `LlmAgent` (output_schema=SupervisorPlan). ADK validates the output
    against the schema but has no repair loop and no node level error handler, so this node asks
    again with the validation error (as agent_core does) and falls back to the router."""

    name: str = "understand"
    description: str = "Rephrase the question and plan the worker tasks."
    rerun_on_resume: bool = True  # required by ADK for a node that calls ctx.run_node
    pipeline: Any = None
    options: Any = None
    agent_node: Any = None

    async def _run_impl(self, *, ctx: Context, node_input: Any):  # noqa: ANN202
        pipeline: AgentPipeline = self.pipeline
        options: AdkOptions = self.options
        envelope = dict(node_input)
        run_ctx = identity_of(ctx)
        question = envelope["effective"]
        rec = RunRecorder()

        start, end = await asyncio.to_thread(pipeline._data_period, run_ctx)  # noqa: SLF001
        layer = pipeline.env.layer
        from datetime import date

        ctx.state["temp:supervisor_prompt"] = load_prompt("supervisor").render(
            data_start=start,
            data_end=end,
            today=date.today().isoformat(),
            metric_names=", ".join(layer.metrics),
            schema=json.dumps(SupervisorPlan.model_json_schema(), separators=(",", ":")),
            examples="",
        )

        plan: SupervisorPlan | None = None
        text, last_error = question, ""
        for attempt in range(options.understand_repairs + 1):
            try:
                out = await ctx.run_node(self.agent_node, node_input=text)
                plan = pipeline._clean_plan(SupervisorPlan.model_validate(out))  # noqa: SLF001
                break
            except NodeInterruptedError:
                raise
            except Exception as exc:  # noqa: BLE001
                cause = root_cause(exc)
                last_error = f"{type(cause).__name__}: {str(cause)[:200]}"
                rec.add("error", "supervisor:invalid", ok=False, error=last_error)
                if isinstance(cause, NodeTimeoutError):
                    break  # a slow model will not answer a repair request faster
                if attempt < options.understand_repairs:
                    rec.retry("supervisor")
                    text = f"{question}\n\n" + load_prompt("repair").render(errors=last_error)
        if plan is not None:
            rec.add(
                "plan",
                "supervisor_plan",
                action=plan.action,
                workers=",".join(t.worker for t in plan.tasks),
                **plan_detail(plan),
            )
            source = "llm"
        else:
            plan = await asyncio.to_thread(pipeline.plan_fallback, question, rec, last_error)
            source = "fallback_router"
        envelope.update(plan=plan.model_dump(mode="json"), source=source)
        yield Event(output=envelope, custom_metadata=trace_of(rec), route=plan.action)


def supervisor_agent(model: Any, options: AdkOptions) -> Any:
    """The supervisor as an agent node: output_schema validates the plan, a callable instruction
    reads the rendered prompt from state (a callable, so ADK does not treat the braces of the JSON
    schema in the prompt as state templates)."""
    agent = LlmAgent(
        name="supervisor",
        description="Supervisor of the marketplace analytics assistant.",
        model=model,
        instruction=lambda c: c.state.get("temp:supervisor_prompt", ""),
        output_schema=SupervisorPlan,
        mode="single_turn",
    )
    return node(agent, name="supervisor", timeout=options.timeouts["understand_call"])


# ---------------------------------------------------------------------------------------------
# Mode B: a coordinator agent that delegates through tools
# ---------------------------------------------------------------------------------------------


class Coordinator(BaseNode):
    """Mode B planning. A coordinator `LlmAgent` has one delegation tool per worker and decides
    itself which workers to call; the node turns the delegations into a plan and the same dispatch,
    compose and verify nodes follow. With no delegation the router plans, as in Mode A. The
    coordinator does not see the workers' results: a delegation is queued and run afterwards, in
    parallel."""

    name: str = "coordinator"
    description: str = "Let the supervisor model choose the workers."
    rerun_on_resume: bool = True
    pipeline: Any = None
    options: Any = None
    model: Any = None

    async def _run_impl(self, *, ctx: Context, node_input: Any):  # noqa: ANN202
        from agent_core.router import extract_slots
        from google.adk.tools import FunctionTool

        pipeline: AgentPipeline = self.pipeline
        options: AdkOptions = self.options
        envelope = dict(node_input)
        run_ctx = identity_of(ctx)
        question = envelope["effective"]
        language = detect_language(question)
        rec = RunRecorder()
        queue: list[tuple[str, str]] = []

        def make_tool(worker: str, doc: str) -> FunctionTool:
            def delegate(instruction: str) -> dict:
                if len(queue) >= options.max_delegations:
                    return {"error": "Too many delegations."}
                text = str(instruction).strip()[:480]
                if len(text) < 3:
                    return {"error": "The instruction is empty."}
                queue.append((worker, text))
                return {"queued": True, "task": f"t{len(queue)}"}

            delegate.__name__ = f"delegate_{worker}"
            delegate.__doc__ = doc
            return FunctionTool(delegate)

        tools = [
            make_tool(
                "analytics",
                "Answer a numeric question about orders, revenue, delivery or customers.",
            ),
            make_tool("reviews", "Summarize what customers write in reviews."),
            make_tool("forecast", "Project revenue or orders for the next months."),
        ]
        start, end = await asyncio.to_thread(pipeline._data_period, run_ctx)  # noqa: SLF001
        from datetime import date

        prompt = load_prompt("supervisor_dynamic").render(
            data_start=start, data_end=end, today=date.today().isoformat()
        )
        cap = options.max_supervisor_steps
        calls = {"n": 0}

        def before_model(callback_context, llm_request):  # noqa: ANN001, ANN202
            from google.adk.models.llm_response import LlmResponse

            calls["n"] += 1
            if calls["n"] > cap:
                return LlmResponse(
                    content=types.Content(role="model", parts=[types.Part(text="DONE")])
                )
            return None

        agent = LlmAgent(
            name="coordinator_agent",
            model=self.model,
            instruction=lambda _: prompt,
            tools=tools,
            mode="single_turn",
            before_model_callback=before_model,
        )
        try:
            await ctx.run_node(
                node(agent, name="coordinator_agent", timeout=options.timeouts["understand_call"]),
                node_input=question,
            )
        except NodeInterruptedError:
            raise
        except Exception as exc:  # noqa: BLE001
            cause = root_cause(exc)
            rec.add("error", "coordinator:failed", ok=False, error=type(cause).__name__)
        if queue:
            tasks = [
                WorkerTask(
                    task_id=f"t{i + 1}",
                    worker=worker,  # type: ignore[arg-type]
                    instruction=text,
                    slots=extract_slots(text, pipeline.categories),
                )
                for i, (worker, text) in enumerate(queue)
            ]
            plan = SupervisorPlan(
                action="answer", language=language, rephrased_query=question[:480], tasks=tasks
            )
            rec.add(
                "plan",
                "supervisor_plan",
                action="answer",
                workers=",".join(t.worker for t in tasks),
                **plan_detail(plan),
            )
            source = "llm"
        else:
            plan = await asyncio.to_thread(pipeline.plan_fallback, question, rec, "no delegation")
            source = "fallback_router"
        envelope.update(plan=plan.model_dump(mode="json"), source=source)
        yield Event(output=envelope, custom_metadata=trace_of(rec), route=plan.action)


# ---------------------------------------------------------------------------------------------
# refuse and clarify
# ---------------------------------------------------------------------------------------------


async def done(ctx: Context, node_input: Any) -> None:
    """Terminal sink for routes that end a run, so ADK finds a matching edge for them."""
    return None


async def refuse(ctx: Context, node_input: Any) -> Event:
    envelope = dict(node_input)
    plan = SupervisorPlan.model_validate(envelope["plan"])
    answer = composer.refusal_answer(plan.language, plan.refusal_reason or "")
    envelope["answer"] = answer.model_dump(mode="json")
    return final_event(envelope, RunRecorder())


def make_clarify(interactive: bool):
    async def clarify(ctx: Context, node_input: Any):  # noqa: ANN202
        """Human in the loop: ask the clarification question as a RequestInput and, with the
        reply, start the run again at the guardrail (one round)."""
        envelope = dict(node_input)
        plan = SupervisorPlan.model_validate(envelope["plan"])
        question = plan.clarification_question or ""
        interactive_now = bool(ctx.state.get("temp:interactive", interactive))
        if interactive_now and envelope.get("clarifications", 0) < 1:
            reply = ctx.resume_inputs.get(CLARIFY_INTERRUPT) if ctx.resume_inputs else None
            if reply is None:
                yield RequestInput(
                    interrupt_id=CLARIFY_INTERRUPT,
                    message=question,
                    payload={"type": CLARIFY_INTERRUPT, "question": question},
                )
                return
            reply_text = str(reply.get("reply") if isinstance(reply, dict) else reply)[:500]
            yield Event(
                output={
                    "question": f"{envelope['question']}\nClarification: {reply_text}",
                    "clarifications": envelope.get("clarifications", 0) + 1,
                },
                route="retry",
            )
            return
        envelope["answer"] = composer.clarify_answer(plan.language, question).model_dump(
            mode="json"
        )
        yield final_event(envelope, RunRecorder(), route="done")

    return clarify


# ---------------------------------------------------------------------------------------------
# dispatch
# ---------------------------------------------------------------------------------------------


class Dispatch(BaseNode):
    """Runs the planned tasks in parallel, each with its own worker agent. A node with
    `rerun_on_resume` so that a pause for approval inside one worker resumes this node, replaying
    the workers that had finished. (A static JoinNode cannot join branches that were not
    triggered, so a variable fan-out is dynamic.)"""

    name: str = "dispatch"
    description: str = "Run the worker agents for the planned tasks."
    rerun_on_resume: bool = True
    pipeline: Any = None
    options: Any = None
    model: Any = None

    def _fallback_pipeline(self, options: AdkOptions) -> AgentPipeline:
        """The reference worker logic used when the tool calling loop yields nothing. It must
        not run free-form SQL that the approval step would have held back."""
        import copy
        from dataclasses import replace

        pipeline: AgentPipeline = self.pipeline
        if not options.require_sql_approval:
            return pipeline
        clone = copy.copy(pipeline)
        clone.config = replace(pipeline.config, sql_fallback=False)
        return clone

    async def _run_impl(self, *, ctx: Context, node_input: Any):  # noqa: ANN202
        envelope = dict(node_input)
        plan = SupervisorPlan.model_validate(envelope["plan"])
        run_ctx = identity_of(ctx)
        options = replace(
            self.options,
            require_sql_approval=bool(
                ctx.state.get("temp:require_sql_approval", self.options.require_sql_approval)
            ),
        )
        rec = RunRecorder()
        started = time.perf_counter()
        pending: set[asyncio.Task[Any]] = set()
        order: dict[asyncio.Task[Any], WorkerTask] = {}
        for task in plan.tasks:
            t = asyncio.create_task(self._one(ctx, task, plan, run_ctx, rec, options))
            pending.add(t)
            order[t] = task
        interrupted: BaseException | None = None
        done_results: dict[str, WorkerResult] = {}
        try:
            while pending:
                done, pending = await asyncio.wait(pending, return_when=asyncio.FIRST_COMPLETED)
                for t in done:
                    exc = t.exception()
                    if isinstance(exc, NodeInterruptedError):
                        interrupted = interrupted or exc
                    elif exc is not None:
                        task = order[t]
                        rec.add(
                            "error",
                            f"worker_error:{task.worker}",
                            ok=False,
                            error=type(root_cause(exc)).__name__,
                        )
                        done_results[task.task_id] = WorkerResult(
                            task_id=task.task_id,
                            worker=task.worker,
                            status="error",
                            error="The worker failed.",
                        )
                    else:
                        res = t.result()
                        done_results[res.task_id] = res
        finally:
            for t in pending:
                t.cancel()
        if interrupted is not None:
            raise interrupted
        results = [done_results[t.task_id] for t in plan.tasks]
        statuses = [r.status for r in results]
        rec.add(
            "worker",
            "aggregate",
            duration_ms=(time.perf_counter() - started) * 1000,
            ok=any(s != "error" for s in statuses),
            statuses=",".join(statuses),
        )
        envelope["results"] = [r.model_dump(mode="json") for r in results]
        yield Event(output=envelope, custom_metadata=trace_of(rec))

    # -- one task ----------------------------------------------------------------------------
    async def _one(
        self,
        ctx: Context,
        task: WorkerTask,
        plan: SupervisorPlan,
        run_ctx: RunContext,
        rec: RunRecorder,
        options: AdkOptions,
    ) -> WorkerResult:
        started = time.perf_counter()
        kit = WorkerKit(self.pipeline, options, self.model, run_ctx, task, plan)
        agent = build_worker_agent(kit)
        wrapped = node(agent, name=agent.name, timeout=self.options.timeouts["worker"])
        try:
            await ctx.run_node(wrapped, node_input=task.instruction)
        except NodeInterruptedError:
            raise
        except Exception as exc:  # noqa: BLE001
            cause = root_cause(exc)
            rec.add("error", f"worker_error:{task.worker}", ok=False, error=type(cause).__name__)
            if isinstance(cause, NodeTimeoutError):
                return self._finish(
                    rec,
                    task,
                    started,
                    WorkerResult(
                        task_id=task.task_id,
                        worker=task.worker,
                        status="error",
                        error="The worker took too long.",
                    ),
                )
            return self._finish(
                rec,
                task,
                started,
                WorkerResult(
                    task_id=task.task_id,
                    worker=task.worker,
                    status="error",
                    error="The worker failed.",
                ),
            )
        if task.worker == "reviews":
            result = await self._reviews_result(ctx, kit, rec)
        else:
            raw = ctx.state.get(result_key(run_ctx.run_id, task.task_id))
            if raw:
                result = WorkerResult.model_validate(raw)
            else:
                rec.add("fallback", f"native_tool_loop:{task.worker}", reason="no tool result")
                result = await asyncio.to_thread(
                    self._fallback_pipeline(options).run_task, task, plan, run_ctx, rec
                )
        return self._finish(rec, task, started, result)

    @staticmethod
    def _finish(
        rec: RunRecorder, task: WorkerTask, started: float, result: WorkerResult
    ) -> WorkerResult:
        rec.add(
            "worker",
            f"worker:{task.worker}",
            duration_ms=(time.perf_counter() - started) * 1000,
            ok=result.status != "error",
            task=task.task_id,
        )
        return result

    async def _reviews_result(self, ctx: Context, kit: WorkerKit, rec: RunRecorder) -> WorkerResult:
        """The review worker: evidence from the tools the agent called (missing ones are fetched
        directly), then a grounded summary from a second agent with output_schema."""
        pipeline, task, plan, run_ctx = kit.pipeline, kit.task, kit.plan, kit.ctx
        get = lambda part: ctx.state.get(evidence_key(run_ctx.run_id, task.task_id, part))  # noqa: E731
        stats, found, topics = get("stats"), get("citations"), get("topics")
        if stats is None or found is None or topics is None:
            rec.add("fallback", "native_tool_loop:reviews", reason="tools not called")
            evidence = await asyncio.to_thread(pipeline.reviews_retrieve, task, run_ctx, rec)
        else:
            evidence = ReviewEvidence(
                stats=ReviewStats.model_validate(stats),
                citations=[Citation.model_validate(c) for c in found],
                topics=[TopicSummary.model_validate(t) for t in topics],
            )
        summary: ReviewSummary | None = None
        if evidence.citations and pipeline.config.review_llm:
            prompt = pipeline.review_summary_prompt(task, plan, evidence.citations, evidence.stats)
            agent = node(
                build_review_summary_agent(kit, prompt, ReviewSummary),
                name=f"review_summary_{task.task_id}",
                timeout=self.options.timeouts["worker"],
            )
            for attempt in range(2):
                try:
                    out = await ctx.run_node(agent, node_input="Summarize the reviews.")
                    summary = ReviewSummary.model_validate(out)
                    break
                except NodeInterruptedError:
                    raise
                except Exception as exc:  # noqa: BLE001
                    rec.add(
                        "error",
                        "review_summary:invalid",
                        ok=False,
                        error=type(root_cause(exc)).__name__,
                    )
                    if attempt == 0:
                        rec.retry("review_summary")
            if summary is None:
                rec.add("fallback", "review_summary_deterministic")
        return await asyncio.to_thread(
            pipeline.reviews_summarize, task, plan, evidence, rec, summary=summary, use_llm=False
        )


# ---------------------------------------------------------------------------------------------
# compose and verify
# ---------------------------------------------------------------------------------------------


def make_compose(pipeline: AgentPipeline):
    async def compose(ctx: Context, node_input: Any) -> Event:
        return await _compose(ctx, node_input, pipeline)

    return compose


def make_verify(pipeline: AgentPipeline):
    async def verify(ctx: Context, node_input: Any) -> Event:
        return await _verify(ctx, node_input, pipeline)

    return verify


async def _compose(ctx: Context, node_input: Any, pipeline: AgentPipeline) -> Event:
    envelope = dict(node_input)
    run_ctx = identity_of(ctx)
    plan = SupervisorPlan.model_validate(envelope["plan"])
    results = [WorkerResult.model_validate(r) for r in envelope["results"]]
    rec = RunRecorder()
    answer, facts, citations = await asyncio.to_thread(
        pipeline.compose_draft, envelope["effective"], plan, results, run_ctx, rec
    )
    envelope["draft"] = {
        "answer": answer.model_dump(mode="json"),
        "facts": [f.model_dump(mode="json") for f in facts],
        "citations": [c.model_dump(mode="json") for c in citations],
    }
    return Event(output=envelope, custom_metadata=trace_of(rec))


async def _verify(ctx: Context, node_input: Any, pipeline: AgentPipeline) -> Event:
    envelope = dict(node_input)
    plan = SupervisorPlan.model_validate(envelope["plan"])
    results = [WorkerResult.model_validate(r) for r in envelope["results"]]
    draft = envelope.pop("draft")
    rec = RunRecorder()
    answer, verified, facts = await asyncio.to_thread(
        pipeline.verify_final,
        envelope["effective"],
        plan,
        results,
        FinalAnswer.model_validate(draft["answer"]),
        [Fact.model_validate(f) for f in draft["facts"]],
        [Citation.model_validate(c) for c in draft["citations"]],
        rec,
    )
    envelope.update(
        answer=answer.model_dump(mode="json"),
        verified=verified,
        facts=[f.model_dump(mode="json") for f in facts],
    )
    history = list(ctx.state.get("history") or [])
    ctx.state["history"] = [
        *history,
        {"role": "user", "content": envelope["question"]},
        {"role": "assistant", "content": answer.markdown},
    ][-40:]
    return final_event(envelope, rec)
