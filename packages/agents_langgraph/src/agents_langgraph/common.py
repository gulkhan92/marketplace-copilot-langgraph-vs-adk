"""Helpers shared by the nodes: identity from the run config, streaming of custom events and
running blocking agent_core code without blocking the event loop."""

from __future__ import annotations

import asyncio
import functools
from collections.abc import Callable
from typing import Any

from agent_core.recorder import RunRecorder
from agent_core.schemas import RunContext
from langchain_core.runnables import RunnableConfig
from langgraph.config import get_stream_writer
from langgraph.types import Command, Overwrite


class IdentityError(PermissionError):
    """The identity in the graph state does not match the identity of the caller."""


def principal(ctx: RunContext | dict[str, Any]) -> tuple[Any, ...]:
    data = ctx.model_dump() if isinstance(ctx, RunContext) else ctx
    return (data.get("user_id"), data.get("role"), data.get("seller_id"))


def ctx_from_config(config: RunnableConfig, claimed: dict[str, Any] | None = None) -> RunContext:
    """The caller identity. It comes from config["configurable"], which only the trusted entry
    point sets. A copy of the identity kept in the state (or carried by a Send payload) must
    match it, so a checkpoint cannot be resumed under another identity."""
    raw = (config.get("configurable") or {}).get("identity")
    if raw is None:
        raise IdentityError("the run has no identity")
    ctx = RunContext.model_validate(raw)
    if claimed and principal(claimed) != principal(ctx):
        raise IdentityError("the identity of the run does not match the state")
    return ctx


def option(config: RunnableConfig, key: str, default: Any) -> Any:
    value = (config.get("configurable") or {}).get(key)
    return default if value is None else value


def events(rec: RunRecorder) -> list[dict[str, Any]]:
    """The events a node recorded, as plain JSON for the state."""
    return [e.model_dump(mode="json") for e in rec.events]


def emit(event: str, **data: Any) -> None:
    """Writes a custom stream event (progress for the UI). A no-op when nobody is streaming."""
    try:
        writer = get_stream_writer()
    except RuntimeError:
        return
    writer({"event": event, **data})


async def blocking[T](fn: Callable[..., T], /, *args: Any, **kwargs: Any) -> T:
    """Runs blocking agent_core code in a thread. Node timeouts rely on asyncio cancellation, so
    a node that blocks the loop could not be timed out."""
    return await asyncio.to_thread(fn, *args, **kwargs)


def _stamp(update: Any, node: str) -> None:
    payload = update.update if isinstance(update, Command) else update
    if not isinstance(payload, dict):
        return
    trace = payload.get("trace")
    raw = trace.value if isinstance(trace, Overwrite) else trace
    for event in raw or []:
        event["detail"] = {**event.get("detail", {}), "node": node}


def labelled(node: str):
    """Decorator for node functions: stamps the node name into the detail of every trace event
    the node returns, so the checkpointed trace says which graph node produced each event."""

    def decorate(fn):
        @functools.wraps(fn)
        async def wrapper(*args: Any, **kwargs: Any):
            update = fn(*args, **kwargs)
            if asyncio.iscoroutine(update):
                update = await update
            _stamp(update, node)
            return update

        return wrapper

    return decorate
