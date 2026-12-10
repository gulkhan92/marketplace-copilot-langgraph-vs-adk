"""Test doubles for the language model. They let the pipeline, the guards and the bake-off
harness be tested without a model server. An oracle answers from the golden set, so a run
with it checks the plumbing, not the quality of any model."""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from typing import Any

from .llm import LLMResponse


class ScriptedLLM:
    """Returns whatever `handler(messages, kwargs)` produces. Records every call."""

    model = "scripted"

    def __init__(
        self, handler: Callable[[list[dict[str, Any]], dict[str, Any]], str | LLMResponse]
    ) -> None:
        self.handler = handler
        self.calls: list[tuple[list[dict[str, Any]], dict[str, Any]]] = []

    def chat(self, messages: list[dict[str, Any]], **kwargs: Any) -> LLMResponse:
        self.calls.append((messages, kwargs))
        out = self.handler(messages, kwargs)
        if isinstance(out, LLMResponse):
            return out
        return LLMResponse(
            text=out,
            tokens_in=50,
            tokens_out=max(1, len(out) // 4),
            latency_ms=1.0,
            model=self.model,
        )


class OracleLLM:
    """Answers each prompt with the golden expectation for the question it recognizes."""

    model = "oracle"

    def __init__(self, items: list[dict[str, Any]]) -> None:
        self.items = {i["question"]: i for i in items}
        self.specs: dict[str, Any] = {}
        self.calls: list[str] = []

    def chat(self, messages: list[dict[str, Any]], **kwargs: Any) -> LLMResponse:
        text = (
            messages[-1]["content"] if messages[0]["role"] != "system" else messages[0]["content"]
        )
        system = messages[0]["content"] if messages[0]["role"] == "system" else ""
        user = messages[-1]["content"]
        if "You are the supervisor" in system:
            self.calls.append("supervisor")
            out = json.dumps(self._plan(user))
        elif "You translate a request into a metric query" in text:
            self.calls.append("spec")
            instruction = re.search(r"Request: (.*)", text).group(1)  # type: ignore[union-attr]
            out = json.dumps(self.specs.get(instruction, {"metrics": ["gmv"]}))
        elif "You summarize customer reviews" in text:
            self.calls.append("reviews")
            ids = [int(i) for i in re.findall(r'<review id="(\d+)">', text)]
            out = json.dumps({"summary": "Customers mention recurring problems with delivery and packaging.",
                              "themes": ["delivery", "packaging"], "cited_review_ids": ids[:2]})  # fmt: skip
        else:
            self.calls.append("other")
            out = "{}"
        return LLMResponse(
            text=out,
            tokens_in=80,
            tokens_out=max(1, len(out) // 4),
            latency_ms=1.0,
            model=self.model,
        )

    def _plan(self, question: str) -> dict[str, Any]:
        item = self.items.get(question)
        language = item["language"] if item and item["language"] in ("en", "pt") else "en"
        base = {"language": language, "rephrased_query": question[:480]}
        if item is None:
            return {**base, "action": "refuse", "refusal_reason": "unknown question"}
        route = item["expected_route"]
        if route == ["clarify"]:
            return {
                **base,
                "action": "clarify",
                "clarification_question": "Which metric and period?",
            }
        if route in (["refuse"], []):
            return {**base, "action": "refuse", "refusal_reason": "outside marketplace analytics"}
        tasks: list[dict[str, Any]] = []
        specs = item.get("expected_spec")
        specs = specs if isinstance(specs, list) else ([specs] if specs else [])
        for worker in route:
            if worker == "analytics":
                for spec in specs or [{"metrics": ["gmv"]}]:
                    instruction = f"{question} [{len(tasks) + 1}]"
                    self.specs[instruction] = spec
                    slots: dict[str, Any] = {}
                    if spec.get("date_from"):
                        slots["date_from"], slots["date_to"] = (
                            spec["date_from"],
                            spec.get("date_to"),
                        )
                    filters = spec.get("filters") or {}
                    slots["state"] = filters.get("state", [])
                    slots["category"] = filters.get("category", [])
                    tasks.append(
                        {
                            "task_id": f"t{len(tasks) + 1}",
                            "worker": "analytics",
                            "instruction": instruction,
                            "slots": slots,
                        }
                    )
            elif worker == "reviews":
                f = item.get("expected_filters") or {}
                tasks.append({"task_id": f"t{len(tasks) + 1}", "worker": "reviews", "instruction": question,
                              "slots": {"state": f.get("state", []), "category": f.get("category", [])}})  # fmt: skip
            else:
                slots = item.get("expected_slots") or {}
                tasks.append(
                    {
                        "task_id": f"t{len(tasks) + 1}",
                        "worker": "forecast",
                        "instruction": question,
                        "slots": slots,
                    }
                )
        return {**base, "action": "answer", "tasks": tasks}
