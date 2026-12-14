"""The Mode A workflow graph.

    START -> guardrail --ok--> understand --answer--> dispatch -> compose -> verify
                  |                 |--refuse--> refuse
                  |                 '--clarify--> clarify --retry--> guardrail
                  '--blocked--> (final event)

ADK 2.x features used on purpose (see docs/ADK.md):
  * Workflow with function nodes, agent nodes (LlmAgent with output_schema) and routes.
  * BaseNode.timeout and RetryConfig on nodes; ctx.run_node for dynamic, parallel worker agents.
  * RequestInput (clarification) and FunctionTool(require_confirmation=...) (SQL approval).
  * before_model_callback / before_tool_callback for step caps, guards and audit.
  * Session state and DatabaseSessionService (schema adk) for persistence."""

from __future__ import annotations

from typing import Any

from agent_core.pipeline import AgentPipeline
from google.adk.workflow import RetryConfig, Workflow, node
from google.adk.workflow._base_node import START

from .nodes import (
    Coordinator,
    Dispatch,
    Understand,
    done,
    make_clarify,
    make_compose,
    make_guardrail,
    make_verify,
    refuse,
    supervisor_agent,
)
from .settings import AdkOptions


def build_workflow(
    pipeline: AgentPipeline, model: Any, options: AdkOptions | None = None
) -> Workflow:
    options = options or AdkOptions()
    retry = RetryConfig(
        max_attempts=options.retry_attempts,
        initial_delay=options.retry_initial_delay,
        jitter=0.0,
        exceptions=["OperationalError"],
    )
    guard = node(make_guardrail(options.default_identity), name="guardrail", rerun_on_resume=False)
    understand = Understand(
        pipeline=pipeline, options=options, agent_node=supervisor_agent(model, options)
    )
    dispatch = Dispatch(pipeline=pipeline, options=options, model=model, retry_config=retry)
    clarify = node(make_clarify(options.interactive), name="clarify", rerun_on_resume=True)
    refuse_node = node(refuse, name="refuse")
    compose = node(make_compose(pipeline), name="compose", timeout=options.timeouts["compose"])
    verify = node(make_verify(pipeline), name="verify")
    return Workflow(
        name="copilot_a",
        description="Marketplace copilot, Mode A: the supervisor plans, the workers execute.",
        edges=[
            (START, guard),
            (guard, {"ok": understand, "blocked": node(done, name="end_blocked")}),
            (understand, {"answer": dispatch, "refuse": refuse_node, "clarify": clarify}),
            (clarify, {"retry": guard, "done": node(done, name="end_clarify")}),
            (dispatch, compose, verify),
        ],
    )


def build_workflow_b(
    pipeline: AgentPipeline, model: Any, options: AdkOptions | None = None
) -> Workflow:
    """Mode B: the coordinator agent chooses the workers through delegation tools. Everything
    after planning is shared with Mode A."""
    options = options or AdkOptions()
    retry = RetryConfig(
        max_attempts=options.retry_attempts,
        initial_delay=options.retry_initial_delay,
        jitter=0.0,
        exceptions=["OperationalError"],
    )
    guard = node(make_guardrail(options.default_identity), name="guardrail", rerun_on_resume=False)
    coordinator = Coordinator(pipeline=pipeline, options=options, model=model)
    dispatch = Dispatch(pipeline=pipeline, options=options, model=model, retry_config=retry)
    clarify = node(make_clarify(options.interactive), name="clarify", rerun_on_resume=True)
    return Workflow(
        name="copilot_b",
        description="Marketplace copilot, Mode B: the coordinator delegates to the workers.",
        edges=[
            (START, guard),
            (guard, {"ok": coordinator, "blocked": node(done, name="end_blocked")}),
            (
                coordinator,
                {"answer": dispatch, "refuse": node(refuse, name="refuse"), "clarify": clarify},
            ),
            (clarify, {"retry": guard, "done": node(done, name="end_clarify")}),
            (
                dispatch,
                node(make_compose(pipeline), name="compose", timeout=options.timeouts["compose"]),
                node(make_verify(pipeline), name="verify"),
            ),
        ],
    )
