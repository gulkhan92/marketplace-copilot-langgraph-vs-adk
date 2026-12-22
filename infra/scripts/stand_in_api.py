"""The API with a scripted stand-in for the language model, for demos and browser tests.

It runs the real adapters (LangGraph and ADK), the real tools and the real database, and replaces only
the model server with a small scripted model that plans and answers a handful of question types by
keyword. The answers come from real queries, but the planning is NOT a model: nothing here measures
quality. Runs report the model name "stand-in (scripted)" so the interface never presents it as a real
model. Use `make llm-up` and `make api` for the real thing.

    POSTGRES_DB=marketplace_perf COOKIE_SECURE=false python infra/scripts/stand_in_api.py

Environment: the same .env as the API; STAND_IN_DELAY_MS slows each model call (default 0) so the
streaming states are visible in a demo; STAND_IN_FAIL_EVERY=N makes every Nth question fail.
"""

from __future__ import annotations

import json
import os
import re
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "data" / "scripts"), str(ROOT / "apps" / "api")]

import uvicorn  # noqa: E402
from agent_core.config import AgentSettings  # noqa: E402
from agent_core.fewshot import FewShotStore  # noqa: E402
from agent_core.llm import LLMResponse, ToolCall  # noqa: E402
from agent_core.pipeline import AgentPipeline  # noqa: E402
from agent_core.router import IntentRouter  # noqa: E402
from agent_core.tools import ToolEnv  # noqa: E402
from agents_adk import AdkCopilot  # noqa: E402
from agents_langgraph import LangGraphCopilot  # noqa: E402
from intent_data import INTENTS  # noqa: E402
from langgraph.checkpoint.memory import InMemorySaver  # noqa: E402
from marketplace_api.config import get_settings  # noqa: E402
from marketplace_api.copilot.engines import CopilotEngines  # noqa: E402
from marketplace_api.main import create_app  # noqa: E402

DELAY = float(os.environ.get("STAND_IN_DELAY_MS", "0")) / 1000
FAIL_EVERY = int(os.environ.get("STAND_IN_FAIL_EVERY", "0"))
SPECS = {
    "orders": {"metrics": ["orders"], "date_from": "2017-08-01", "date_to": "2017-08-31"},
    "gmv": {
        "metrics": ["gmv"],
        "grain": "month",
        "date_from": "2017-01-01",
        "date_to": "2017-12-31",
    },
    "categories": {
        "metrics": ["gmv"],
        "dimensions": ["category"],
        "order_by": "gmv",
        "descending": True,
        "limit": 5,
    },
    "states": {
        "metrics": ["on_time_rate"],
        "dimensions": ["state"],
        "order_by": "on_time_rate",
        "descending": False,
        "limit": 6,
    },
}
REVIEW_JSON = json.dumps(
    {
        "summary": "Customers mention delivery delays and packaging.",
        "themes": ["delivery", "packaging"],
        "cited_review_ids": [],
    }
)


def kind_of(question: str) -> str:
    q = question.lower()
    if re.search(r"review|avalia|complain|say about|dizem|coment", q):
        return "reviews"
    if re.search(r"forecast|project|previs", q):
        return "forecast"
    if re.search(r"categor", q):
        return "categories"
    if re.search(r"state|estado|on-time|prazo", q):
        return "states"
    if re.search(r"gmv|revenue by|receita|by month", q):
        return "gmv"
    return "orders"


def request_of(messages: list[dict[str, Any]]) -> str:
    for message in messages:
        found = re.search(r"Request: (.*)", str(message.get("content", "")))
        if found:
            return found.group(1).strip()
    return str(messages[-1]["content"])


class StandInModel:
    model = "stand-in (scripted)"
    calls = 0

    def chat(self, messages: list[dict[str, Any]], **kwargs: Any) -> LLMResponse:
        if DELAY:
            time.sleep(DELAY)
        names = {t["function"]["name"] for t in kwargs.get("tools") or []}
        first = messages[0]["content"] if messages else ""
        if names:
            return self._tool_turn(messages, names)
        if "You are the supervisor" in first:
            question = messages[-1]["content"]
            worker = {"reviews": "reviews", "forecast": "forecast"}.get(
                kind_of(question), "analytics"
            )
            language = (
                "pt"
                if re.search(r"quais|qual |taxa|entrega|clientes|avalia", question.lower())
                else "en"
            )
            text = json.dumps(
                {
                    "action": "answer",
                    "language": language,
                    "rephrased_query": question[:200],
                    "tasks": [
                        {
                            "task_id": "t1",
                            "worker": worker,
                            "instruction": question[:300],
                            "slots": {},
                        }
                    ],
                }
            )
        elif "metric query" in first:
            text = json.dumps(
                SPECS[kind_of(request_of(messages))]
                if kind_of(request_of(messages)) in SPECS
                else SPECS["orders"]
            )
        elif "summarize customer reviews" in first:
            text = REVIEW_JSON
        else:
            text = "{}"
        return LLMResponse(
            text=text,
            tokens_in=60 + len(first) // 40,
            tokens_out=max(1, len(text) // 4),
            latency_ms=1.0,
            model=self.model,
        )

    def _tool_turn(self, messages: list[dict[str, Any]], names: set[str]) -> LLMResponse:
        done = sum(m["role"] == "tool" for m in messages)
        request = request_of(messages)

        def call(name: str, args: dict[str, Any]) -> LLMResponse:
            return LLMResponse(
                text="",
                tool_calls=[ToolCall(name, json.dumps(args))],
                tokens_in=40,
                tokens_out=12,
                latency_ms=1.0,
                model=self.model,
            )

        finish = LLMResponse(
            text="Done.", tokens_in=40, tokens_out=3, latency_ms=1.0, model=self.model
        )
        if "run_metric_query" in names:
            return (
                finish
                if done
                else call(
                    "run_metric_query", {"spec": SPECS.get(kind_of(request), SPECS["orders"])}
                )
            )
        if "search_reviews" in names:
            steps = [
                ("get_review_stats", {}),
                ("search_reviews", {"query": "atraso entrega"}),
                ("get_review_topics", {}),
            ]
            return call(*steps[done]) if done < len(steps) else finish
        if "forecast_revenue" in names:
            return (
                finish if done else call("forecast_revenue", {"metric": "gmv", "horizon_months": 3})
            )
        return finish


class FlakyModel(StandInModel):
    """Every Nth supervisor call raises, so the failure and retry states can be seen."""

    count = 0

    def chat(self, messages: list[dict[str, Any]], **kwargs: Any) -> LLMResponse:
        if "You are the supervisor" in (messages[0]["content"] if messages else ""):
            FlakyModel.count += 1
            if FAIL_EVERY and FlakyModel.count % FAIL_EVERY == 0:
                raise RuntimeError("stand-in failure for the demo")
        return super().chat(messages, **kwargs)


def pipeline() -> AgentPipeline:
    env = ToolEnv(settings=AgentSettings())
    return AgentPipeline(FlakyModel(), env, router=IntentRouter(INTENTS), fewshot=FewShotStore([]))


async def build_langgraph(stack):  # noqa: ANN001, ANN201
    return LangGraphCopilot(pipeline(), checkpointer=InMemorySaver())


async def build_adk(stack):  # noqa: ANN001, ANN201
    return AdkCopilot(pipeline())


def main() -> None:
    engines = CopilotEngines(
        {"langgraph": build_langgraph, "adk": build_adk}, model_name=StandInModel.model
    )
    app = create_app(get_settings(), engines)
    settings = get_settings()
    uvicorn.run(
        app, host=settings.api_host, port=settings.api_port, log_config=None, access_log=False
    )


if __name__ == "__main__":
    main()
