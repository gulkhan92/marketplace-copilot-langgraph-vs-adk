"""Framework-neutral data contracts shared by every agent implementation."""

from __future__ import annotations

import uuid
from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .semantic import MetricQuerySpec

Language = Literal["en", "pt"]
WorkerName = Literal["analytics", "reviews", "forecast"]
ROLES = ("admin", "analyst", "seller", "viewer")
COPILOT_ROLES = ("admin", "analyst", "seller")


class RunContext(BaseModel):
    """Identity of the caller. It reaches every tool, which applies it as database scope."""

    model_config = ConfigDict(frozen=True)

    user_id: str | None = None
    role: Literal["admin", "analyst", "seller", "viewer"]
    seller_id: str | None = None
    run_id: str = Field(default_factory=lambda: uuid.uuid4().hex)

    @model_validator(mode="after")
    def _check_scope(self) -> RunContext:
        if (self.role == "seller") != (self.seller_id is not None):
            raise ValueError("seller_id is required for the seller role and only for it")
        return self


class Slots(BaseModel):
    """Values the supervisor extracts from the question."""

    date_from: date | None = None
    date_to: date | None = None
    state: list[str] = []
    category: list[str] = []
    seller_id: list[str] = []
    metric: str | None = None
    horizon_months: int | None = Field(default=None, ge=1, le=12)


class WorkerTask(BaseModel):
    task_id: str = Field(default="t1", max_length=20)
    worker: WorkerName
    instruction: str = Field(min_length=3, max_length=500)
    slots: Slots = Field(default_factory=Slots)


class SupervisorPlan(BaseModel):
    """Output of the supervisor: a guarded, rephrased request and the tasks to run."""

    action: Literal["answer", "clarify", "refuse"]
    language: Language
    rephrased_query: str = Field(min_length=3, max_length=500)
    tasks: list[WorkerTask] = Field(default_factory=list, max_length=3)
    clarification_question: str | None = Field(default=None, max_length=300)
    refusal_reason: str | None = Field(default=None, max_length=300)

    @model_validator(mode="after")
    def _check_action(self) -> SupervisorPlan:
        if self.action == "answer" and not self.tasks:
            raise ValueError("an answer plan needs at least one task")
        if self.action == "clarify" and not self.clarification_question:
            raise ValueError("a clarify plan needs a clarification_question")
        if self.action == "refuse" and not self.refusal_reason:
            raise ValueError("a refuse plan needs a refusal_reason")
        if self.action != "answer" and self.tasks:
            raise ValueError("only an answer plan carries tasks")
        ids = [t.task_id for t in self.tasks]
        if len(set(ids)) != len(ids):
            raise ValueError("task ids must be unique")
        return self


class Fact(BaseModel):
    """A value a worker produced. The verifier accepts only numbers that match a fact."""

    name: str
    value: float | str
    unit: Literal["currency_brl", "integer", "percent", "ratio", "days", "score", "text"] = "text"
    detail: str | None = None


class Citation(BaseModel):
    review_id: int
    excerpt: str = Field(max_length=400)
    language: str = "pt"
    score: int | None = None


class WorkerResult(BaseModel):
    task_id: str
    worker: WorkerName
    status: Literal["ok", "empty", "error"]
    summary: str = ""
    facts: list[Fact] = []
    rows: list[dict[str, Any]] = []
    citations: list[Citation] = []
    spec: MetricQuerySpec | None = None
    path: Literal["spec", "sql", "tools", "forecast", ""] = ""
    error: str | None = None


class ChartSpec(BaseModel):
    """Chart description produced deterministically from worker data."""

    kind: Literal["line", "bar", "table"]
    title: str
    x: str
    y: str
    unit: str = "integer"
    points: list[dict[str, Any]] = Field(max_length=200)


class FinalAnswer(BaseModel):
    language: Language
    markdown: str
    route: list[WorkerName] = []
    charts: list[ChartSpec] = []
    citations: list[Citation] = []
    follow_ups: list[str] = Field(default_factory=list, max_length=3)
    indicative_only: bool = False
    status: Literal["answered", "clarify", "refused", "failed"] = "answered"


class TraceEvent(BaseModel):
    seq: int
    type: Literal[
        "guard", "llm", "tool", "plan", "worker", "fallback", "verify", "compose", "error"
    ]
    name: str
    duration_ms: float = 0.0
    tokens_in: int = 0
    tokens_out: int = 0
    ok: bool = True
    detail: dict[str, Any] = {}
