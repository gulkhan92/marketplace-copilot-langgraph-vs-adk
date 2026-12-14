"""Typed graph state. Every value is plain JSON (dicts, lists, strings, numbers), so the
Postgres checkpointer stores it without custom serialization and a run can resume in another
process. Pydantic objects are rebuilt inside nodes with model_validate."""

from __future__ import annotations

import operator
from typing import Annotated, Any, TypedDict


def add_trace(
    left: list[dict[str, Any]] | None, right: list[dict[str, Any]] | None
) -> list[dict[str, Any]]:
    """Reducer of the trace channel: appends events and renumbers `seq` so the trace stays
    contiguous when parallel workers and subgraphs each number their own events from 1."""
    merged = list(left or [])
    for event in right or []:
        merged.append({**event, "seq": len(merged) + 1})
    return merged


class GraphState(TypedDict, total=False):
    # input
    question: str
    mode: str  # "A" (plan then execute) or "B" (supervisor delegates dynamically)
    # identity, copied from config["configurable"] by the guardrail node, never from the input
    identity: dict[str, Any]
    # conversation memory across turns of one thread
    messages: Annotated[list[dict[str, str]], operator.add]
    # one run
    effective_question: str
    guard: dict[str, Any]
    plan: dict[str, Any] | None
    plan_source: str
    results: Annotated[list[dict[str, Any]], operator.add]
    draft: dict[str, Any] | None
    answer: dict[str, Any] | None
    verified: bool
    facts: list[dict[str, Any]]
    clarifications: int
    continuing: bool
    trace: Annotated[list[dict[str, Any]], add_trace]


class WorkerState(TypedDict, total=False):
    """State of a worker subgraph. Only `results` and `trace` share a name with the parent
    state, so only they flow back. The other keys are private to the subgraph."""

    # input (the payload of the Send that starts the worker)
    task: dict[str, Any]
    wplan: dict[str, Any]
    wctx: dict[str, Any]
    # loop state
    wmsgs: list[dict[str, Any]]
    wreply: str
    werror: str
    attempts: int
    smsgs: list[dict[str, Any]]
    sreply: str
    ssql: str
    serror: str
    sql_attempts: int
    evidence: dict[str, Any]
    wresult: dict[str, Any] | None
    t0: float
    # output
    results: Annotated[list[dict[str, Any]], operator.add]
    trace: Annotated[list[dict[str, Any]], add_trace]
