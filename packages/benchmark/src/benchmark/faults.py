"""Fault injection. A fault wraps the model client or the tool environment of the shared
pipeline, so it hits both framework adapters in exactly the same way.

| Fault            | Injection                                                              | Persistence |
|------------------|------------------------------------------------------------------------|-------------|
| tool_timeout     | the first database connection of a run raises QueryCanceled            | transient   |
| malformed_llm    | the first model reply of a run is not valid JSON                       | transient   |
| database_error   | the first two database connections raise OperationalError              | transient   |
| worker_crash     | the reviews worker's connection raises RuntimeError (not a ToolError)  | permanent   |
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import psycopg
from agent_core.llm import LLMResponse

FAULTS = ("tool_timeout", "malformed_llm", "database_error", "worker_crash")
MALFORMED = "Sure! Here is the answer: {not valid json"
CATEGORIES_FOR_FAULTS = ("single_metric", "filtered", "multi_worker", "review_insight")


@dataclass
class FaultState:
    fault: str
    failures_left: int = 0
    triggered: int = 0

    @classmethod
    def new(cls, fault: str) -> FaultState:
        left = {"tool_timeout": 1, "malformed_llm": 1, "database_error": 2, "worker_crash": 10**6}
        return cls(fault, left[fault])


class FaultyEnv:
    """The tool environment with a failing `connect`. Everything else is delegated."""

    def __init__(self, inner: Any, state: FaultState) -> None:
        self._inner = inner
        self.state = state

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)

    @property
    def embedder(self) -> Any:
        return self._inner.embedder

    @embedder.setter
    def embedder(self, value: Any) -> None:
        self._inner.embedder = value

    def connect(self, role: str) -> Any:
        fault = self.state.fault
        if fault == "worker_crash":
            if role == "agent_reviews":
                self.state.triggered += 1
                raise RuntimeError("injected worker crash")
        elif fault in ("tool_timeout", "database_error") and self.state.failures_left > 0:
            self.state.failures_left -= 1
            self.state.triggered += 1
            if fault == "tool_timeout":
                raise psycopg.errors.QueryCanceled("canceling statement due to statement timeout")
            raise psycopg.OperationalError("injected: could not connect to server")
        return self._inner.connect(role)


class FaultyLLM:
    """A model client whose first reply is malformed."""

    def __init__(self, inner: Any, state: FaultState) -> None:
        self._inner = inner
        self.state = state
        self.model = getattr(inner, "model", "unknown")

    def chat(self, messages: list[dict[str, Any]], **kwargs: Any) -> LLMResponse:
        if self.state.fault == "malformed_llm" and self.state.failures_left > 0:
            self.state.failures_left -= 1
            self.state.triggered += 1
            return LLMResponse(text=MALFORMED, tokens_in=10, tokens_out=8, model=self.model)
        return self._inner.chat(messages, **kwargs)


def classify(completed: bool, failed: bool, route_ok: bool | None, triggered: int) -> str:
    """crashed: the run raised or hung. degraded: it finished with a failure answer or the wrong
    route. recovered: it finished with a normal answer on the expected route. `not_triggered`
    marks a run that never reached the fault, which is excluded from the rates."""
    if not triggered:
        return "not_triggered"
    if not completed:
        return "crashed"
    if failed or not route_ok:
        return "degraded"
    return "recovered"
