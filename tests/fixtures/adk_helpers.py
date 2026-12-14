"""Stand-in models and builders for the ADK tests. They answer the supervisor, the native tool
calling of the worker agents and the review summary, so the orchestration can be tested without a
model server."""

from __future__ import annotations

import json
import re
from typing import Any

from agent_core.fewshot import FewShotStore
from agent_core.llm import LLMResponse, ToolCall
from agent_core.pipeline import AgentPipeline, PipelineConfig
from agent_core.router import IntentRouter, review_search_terms
from agent_core.schemas import RunContext
from agent_core.testing import OracleLLM, ScriptedLLM
from agents_adk import AdkCopilot, AdkOptions

ANALYST = RunContext(role="analyst")
ADMIN = RunContext(role="admin", user_id="admin-1")
SPEC = {"metrics": ["orders"], "date_from": "2017-08-01", "date_to": "2017-08-31"}
SQL = "SELECT SUM(price) AS gmv FROM analytics.order_items_enriched WHERE is_valid"
REVIEW_JSON = json.dumps(
    {"summary": "Delivery problems.", "themes": ["delivery"], "cited_review_ids": []}
)


def make_pipeline(env, llm, **config) -> AgentPipeline:
    from intent_data import INTENTS

    return AgentPipeline(
        llm,
        env,
        router=IntentRouter(INTENTS),
        fewshot=FewShotStore([]),
        config=PipelineConfig(**config),
    )


def make_copilot(env, llm, *, service=None, options=None, **config) -> AdkCopilot:
    return AdkCopilot(
        make_pipeline(env, llm, **config), session_service=service, options=options or AdkOptions()
    )


def plan(*tasks: tuple[str, str], language: str = "en") -> str:
    return json.dumps(
        {
            "action": "answer",
            "language": language,
            "rephrased_query": tasks[0][1],
            "tasks": [
                {"task_id": f"t{i + 1}", "worker": w, "instruction": text, "slots": {}}
                for i, (w, text) in enumerate(tasks)
            ],
        }
    )


def _request_of(messages: list[dict[str, Any]]) -> str:
    system = messages[0]["content"] if messages and messages[0]["role"] == "system" else ""
    found = re.search(r"Request: (.*)", system)
    return found.group(1).strip() if found else ""


def _tool_names(kwargs: dict[str, Any]) -> set[str]:
    return {t["function"]["name"] for t in kwargs.get("tools") or []}


def _call(name: str, args: dict[str, Any]) -> LLMResponse:
    return LLMResponse(
        text="",
        tool_calls=[ToolCall(name, json.dumps(args))],
        tokens_in=40,
        tokens_out=12,
        latency_ms=1.0,
    )


def _done() -> LLMResponse:
    return LLMResponse(text="Done.", tokens_in=40, tokens_out=3, latency_ms=1.0)


class ToolOracle:
    """The golden-set oracle for ADK: supervisor plans and review summaries come from OracleLLM,
    and the workers get the tool calls a good model would make."""

    model = "tool-oracle"

    def __init__(self, items: list[dict[str, Any]]) -> None:
        self.oracle = OracleLLM(items)
        self.items = {i["question"]: i for i in items}
        self.calls = 0

    def chat(self, messages: list[dict[str, Any]], **kwargs: Any) -> LLMResponse:
        self.calls += 1
        names = _tool_names(kwargs)
        if not names:
            return self.oracle.chat(messages, **kwargs)
        done_calls = sum(m["role"] == "tool" for m in messages)
        request = _request_of(messages)
        if "run_metric_query" in names:
            if done_calls:
                return _done()
            spec = self.oracle.specs.get(request, {"metrics": ["gmv"]})
            return _call("run_metric_query", {"spec": spec})
        if "search_reviews" in names:
            steps = [
                ("get_review_stats", {}),
                ("search_reviews", {"query": review_search_terms(request)}),
                ("get_review_topics", {}),
            ]
            return _call(*steps[done_calls]) if done_calls < len(steps) else _done()
        if "forecast_revenue" in names:
            return _done() if done_calls else _call("forecast_revenue", {})
        return _done()


def scripted(
    *, plan_json: str, calls: list[Any] | None = None, summary: str = REVIEW_JSON, supervisor=None
):
    """A model for the tests. `calls` is the sequence of analytics worker turns: a tuple
    (tool name, arguments), or a string for a text reply. After the list it replies "Done.".
    Review and forecast workers make the standard calls."""
    sequence = calls if calls is not None else [("run_metric_query", {"spec": SPEC})]

    def handler(messages, kwargs):
        first = messages[0]["content"] if messages else ""
        names = _tool_names(kwargs)
        if not names:
            if "You are the supervisor" in first:
                return supervisor(messages) if supervisor else plan_json
            if "summarize customer reviews" in first:
                return summary
            if "metric query" in first:
                return json.dumps(SPEC)
            if "Write one PostgreSQL SELECT" in first:
                return SQL
            return "{}"
        turn = sum(m["role"] == "tool" for m in messages)
        if "run_metric_query" in names:
            if turn < len(sequence):
                step = sequence[turn]
                return step if isinstance(step, str) else _call(*step)
            return _done()
        if "search_reviews" in names:
            steps = [
                ("get_review_stats", {}),
                ("search_reviews", {"query": "atraso or entrega"}),
                ("get_review_topics", {}),
            ]
            return _call(*steps[turn]) if turn < len(steps) else _done()
        if "forecast_revenue" in names:
            return (
                _done()
                if turn
                else _call("forecast_revenue", {"metric": "gmv", "horizon_months": 3})
            )
        return _done()

    return ScriptedLLM(handler)


def clarify_then_answer():
    """A supervisor that asks for clarification, then plans once the reply is in the question."""

    def supervisor(messages):
        question = messages[-1]["content"]
        if "Clarification:" in question:
            return plan(("analytics", "Orders in August 2017"))
        return json.dumps(
            {
                "action": "clarify",
                "language": "en",
                "rephrased_query": question[:200],
                "clarification_question": "Which metric and period?",
            }
        )

    return scripted(plan_json="{}", supervisor=supervisor)
