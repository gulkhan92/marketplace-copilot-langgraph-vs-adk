"""Stand-in models and builders for the LangGraph tests."""

from __future__ import annotations

import json

from agent_core.fewshot import FewShotStore
from agent_core.pipeline import AgentPipeline, PipelineConfig
from agent_core.router import IntentRouter
from agent_core.schemas import RunContext
from agent_core.testing import ScriptedLLM
from agents_langgraph import LangGraphCopilot

ANALYST = RunContext(role="analyst")
SQL = "SELECT SUM(price) AS gmv FROM analytics.order_items_enriched WHERE is_valid"
SPEC = {"metrics": ["orders"], "date_from": "2017-08-01", "date_to": "2017-08-31"}


def make_pipeline(env, llm, **config) -> AgentPipeline:
    from intent_data import INTENTS

    return AgentPipeline(
        llm,
        env,
        router=IntentRouter(INTENTS),
        fewshot=FewShotStore([]),
        config=PipelineConfig(**config),
    )


def make_copilot(env, llm, *, saver=None, options=None, **config) -> LangGraphCopilot:
    return LangGraphCopilot(make_pipeline(env, llm, **config), checkpointer=saver, options=options)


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


def scripted(*, plan_json: str, spec: str | list[str] | None = None, sql: str = SQL, summary=None):
    """A model that answers each kind of prompt. `spec` may be a list: replies in order, the
    last one repeating."""
    specs = [spec] if isinstance(spec, str) else list(spec or [json.dumps(SPEC)])
    counter = {"spec": 0}

    def handler(messages, kwargs):
        first = messages[0]["content"]
        if "You are the supervisor" in first:
            return plan_json
        if "metric query" in first:
            i = min(counter["spec"], len(specs) - 1)
            counter["spec"] += 1
            return specs[i]
        if "Write one PostgreSQL SELECT" in first:
            return sql
        if "summarize customer reviews" in first:
            return summary or json.dumps(
                {"summary": "Delivery problems.", "themes": ["delivery"], "cited_review_ids": []}
            )
        return "{}"

    return ScriptedLLM(handler)


def pick(golden, category: str, language: str = "en") -> dict:
    return next(i for i in golden if i["category"] == category and i["language"] == language)


def clarify_then_answer():
    """A supervisor that asks for clarification, then plans once the reply is in the question."""

    def handler(messages, kwargs):
        first = messages[0]["content"]
        if "You are the supervisor" in first:
            question = messages[-1]["content"]
            if "Clarification:" in question:
                return plan(("analytics", "Orders in August 2017"))
            return json.dumps(
                {
                    "action": "clarify",
                    "language": "en",
                    "rephrased_query": question,
                    "clarification_question": "Which metric and period?",
                }
            )
        if "metric query" in first:
            return json.dumps(SPEC)
        return "{}"

    return ScriptedLLM(handler)
