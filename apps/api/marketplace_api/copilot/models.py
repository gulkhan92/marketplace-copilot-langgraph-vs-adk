"""Request and response models and the typed server sent events.

Every event the stream can carry has a model here. The mapper builds its events through these
models, and the contract tests validate each emitted event against them for both frameworks."""

from __future__ import annotations

import uuid
from typing import Any, Literal

from agent_core.schemas import ChartSpec, Citation
from pydantic import BaseModel, ConfigDict, Field, field_validator

Framework = Literal["langgraph", "adk"]
Mode = Literal["A", "B"]
FRAMEWORKS: tuple[str, ...] = ("langgraph", "adk")


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    conversation_id: uuid.UUID | None = Field(
        default=None, description="Continue a conversation. A new one is created when omitted."
    )
    message: str = Field(min_length=1, max_length=2000)
    framework: Framework = "langgraph"
    mode: Mode = "A"

    @field_validator("message")
    @classmethod
    def not_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("The message must not be blank.")
        return value


class CompareRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    conversation_id: uuid.UUID | None = None
    message: str = Field(min_length=1, max_length=2000)
    mode: Mode = "A"

    @field_validator("message")
    @classmethod
    def not_blank(cls, value: str) -> str:
        return ChatRequest.not_blank(value)


class LlmStatus(BaseModel):
    status: Literal["up", "down", "unchecked"] = Field(
        description="`down` when the model server does not answer. Dashboards are unaffected."
    )
    model: str
    detail: str | None = None


class QueueStatus(BaseModel):
    running: int
    waiting: int
    max_concurrent: int
    max_queue: int


class CopilotStatus(BaseModel):
    """Whether the copilot can take a question now. The page shows it before the user types."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "available": True,
                    "llm": {"status": "up", "model": "mlx-community/Qwen3.5-2B-OptiQ-4bit"},
                    "frameworks": ["langgraph", "adk"],
                    "queue": {"running": 0, "waiting": 0, "max_concurrent": 1, "max_queue": 8},
                }
            ]
        }
    )

    available: bool
    llm: LlmStatus
    frameworks: list[str]
    queue: QueueStatus


class FeedbackRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rating: Literal[-1, 1] = Field(description="1 for thumbs up, -1 for thumbs down.")
    reason: str | None = Field(default=None, max_length=500)


# Events ---------------------------------------------------------------------------------------


class Event(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Queued(Event):
    position: int = Field(ge=1, description="Place in the queue; 1 runs next.")
    ahead: int = Field(ge=0)


class RunStarted(Event):
    run_id: uuid.UUID
    conversation_id: uuid.UUID
    framework: Framework
    mode: Mode
    model: str


class StepStarted(Event):
    node: str


class TraceOut(Event):
    seq: int
    type: str
    name: str
    node: str | None = None
    duration_ms: float
    tokens_in: int
    tokens_out: int
    ok: bool
    detail: dict[str, Any] = {}


class PlanTask(Event):
    task_id: str
    worker: str
    instruction: str


class PlanOut(Event):
    action: str
    intent: str
    rephrased_query: str | None = None
    language: str | None = None
    tasks: list[PlanTask] = []
    source: str


class ToolCallOut(Event):
    name: str
    node: str | None = None


class ToolResultOut(Event):
    name: str
    ok: bool
    duration_ms: float
    summary: str = Field(max_length=240, description="Truncated: an error text, if any.")


class TokenOut(Event):
    text: str


class AnswerOut(Event):
    status: Literal["answered", "clarify", "refused", "failed"]
    language: Literal["en", "pt"]
    markdown: str
    route: list[str] = []
    follow_ups: list[str] = []
    indicative_only: bool = False
    verified: bool = True
    plan_source: str = ""


class ChartOut(Event):
    chart: ChartSpec


class CitationsOut(Event):
    citations: list[Citation]


class NeedsInput(Event):
    payload: dict[str, Any]


class RunFinished(Event):
    run_id: uuid.UUID
    status: str
    metrics: dict[str, Any]


class ErrorOut(Event):
    code: str
    message: str
    run_id: uuid.UUID | None = None


EVENT_MODELS: dict[str, type[Event]] = {
    "queued": Queued,
    "run_started": RunStarted,
    "step_started": StepStarted,
    "trace": TraceOut,
    "plan": PlanOut,
    "tool_call": ToolCallOut,
    "tool_result": ToolResultOut,
    "token": TokenOut,
    "answer": AnswerOut,
    "chart": ChartOut,
    "citations": CitationsOut,
    "needs_input": NeedsInput,
    "run_finished": RunFinished,
    "error": ErrorOut,
}
# The events every completed run carries, whatever the framework.
REQUIRED_EVENTS = ("run_started", "step_started", "trace", "plan", "answer", "run_finished")


class RunSummary(BaseModel):
    """One framework's outcome in a comparison."""

    framework: Framework
    run_id: uuid.UUID
    status: str
    plan: PlanOut | None = None
    answer: AnswerOut | None = None
    charts: list[ChartSpec] = []
    citations: list[Citation] = []
    metrics: dict[str, Any] = {}
    trace: list[TraceOut] = []
    error: ErrorOut | None = None


class CompareResponse(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "conversation_id": "0b6f6c52-37a4-4d8e-9a55-1c2b3d4e5f60",
                    "mode": "A",
                    "timing_note": "The frameworks ran one after the other on the same model server. Timings are sequential measurements and are not a controlled benchmark.",
                    "runs": [
                        {
                            "framework": "langgraph",
                            "run_id": "6f1c2a5e-9d3b-4a67-8c1e-0b2f4d7a9e11",
                            "status": "finished",
                            "metrics": {"total_ms": 1480.2, "llm_calls": 3},
                        }
                    ],
                }
            ]
        }
    )

    conversation_id: uuid.UUID
    mode: Mode
    timing_note: str = (
        "The frameworks ran one after the other on the same model server. Timings are "
        "sequential measurements and are not a controlled benchmark."
    )
    runs: list[RunSummary]


class FeedbackOut(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "feedback_id": "9d2c1f3e-5b7a-4c80-8e11-2a3b4c5d6e7f",
                    "run_id": "6f1c2a5e-9d3b-4a67-8c1e-0b2f4d7a9e11",
                    "rating": 1,
                }
            ]
        }
    )

    feedback_id: uuid.UUID
    run_id: uuid.UUID
    rating: int


class MessageOut(BaseModel):
    message_id: uuid.UUID
    role: Literal["user", "assistant"]
    content: str
    payload: dict[str, Any] = {}
    created_at: str


class ConversationOut(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "conversation_id": "0b6f6c52-37a4-4d8e-9a55-1c2b3d4e5f60",
                    "title": "How many orders in August 2017?",
                    "created_at": "2026-12-14T10:00:00+00:00",
                    "messages": [],
                }
            ]
        }
    )

    conversation_id: uuid.UUID
    title: str | None
    created_at: str
    messages: list[MessageOut] = []


class ConversationList(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "conversations": [
                        {
                            "conversation_id": "0b6f6c52-37a4-4d8e-9a55-1c2b3d4e5f60",
                            "title": "How many orders in August 2017?",
                            "created_at": "2026-12-14T10:00:00+00:00",
                            "messages": [],
                        }
                    ]
                }
            ]
        }
    )

    conversations: list[ConversationOut]


class StepOut(BaseModel):
    seq: int
    event_type: str
    node: str | None
    duration_ms: int | None
    payload: dict[str, Any]


class RunOut(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "run_id": "6f1c2a5e-9d3b-4a67-8c1e-0b2f4d7a9e11",
                    "conversation_id": "0b6f6c52-37a4-4d8e-9a55-1c2b3d4e5f60",
                    "framework": "adk",
                    "mode": "A",
                    "model": "local-model",
                    "status": "finished",
                    "query": "How many orders in August 2017?",
                    "metrics": {"total_ms": 1480.2},
                    "started_at": "2026-12-14T10:00:00+00:00",
                    "finished_at": "2026-12-14T10:00:02+00:00",
                    "steps": [
                        {
                            "seq": 1,
                            "event_type": "guard",
                            "node": "guardrail",
                            "duration_ms": 0,
                            "payload": {"name": "input_guard", "ok": True},
                        }
                    ],
                }
            ]
        }
    )

    run_id: uuid.UUID
    conversation_id: uuid.UUID | None
    framework: Framework
    mode: Mode
    model: str
    status: str
    query: str
    metrics: dict[str, Any]
    started_at: str
    finished_at: str | None
    steps: list[StepOut] = []
