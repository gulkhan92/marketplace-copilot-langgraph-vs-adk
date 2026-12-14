"""Maps LangGraph stream parts to the normalized events every framework adapter emits.

Stream modes used: "updates" (what each node returned) and "custom" (progress events written by
nodes). A node update that carries trace events becomes one TraceEvent per event, with the node
name in `detail.node`. Everything the UI needs is derived from three event kinds:

    {"type": "trace", "event": TraceEvent}        a step, tool call, model call, guard, ...
    {"type": "progress", "event": str, ...}       a node started (custom stream)
    {"type": "interrupt", "id", "payload"}        the run is waiting for a person"""

from __future__ import annotations

from typing import Any

from agent_core.schemas import TraceEvent
from langgraph.types import Overwrite

# Parent updates of these nodes carry no trace events of their own worth a node label.
HANDLER_PREFIX = "__error_handler__"


def _plain(value: Any) -> Any:
    return value.value if isinstance(value, Overwrite) else value


class StreamNormalizer:
    """Stateful: keeps the running sequence number of the normalized trace."""

    def __init__(self) -> None:
        self.seq = 0
        self.events: list[TraceEvent] = []

    def feed(self, part: dict[str, Any]) -> list[dict[str, Any]]:
        kind, data = part.get("type"), part.get("data")
        if kind == "custom" and isinstance(data, dict):
            return [{"type": "progress", **data}]
        if kind != "updates" or not isinstance(data, dict):
            return []
        out: list[dict[str, Any]] = []
        for node, update in data.items():
            if node == "__interrupt__":
                for item in update:
                    out.append(
                        {
                            "type": "interrupt",
                            "id": getattr(item, "id", None),
                            "payload": getattr(item, "value", None),
                        }
                    )
                continue
            if not isinstance(update, dict):
                continue
            events = _plain(update.get("trace")) or []
            label = node.removeprefix(HANDLER_PREFIX) if node.startswith(HANDLER_PREFIX) else node
            for raw in events:
                self.seq += 1
                detail = {**raw.get("detail", {}), "node": label}
                event = TraceEvent.model_validate({**raw, "seq": self.seq, "detail": detail})
                self.events.append(event)
                out.append({"type": "trace", "event": event})
        return out
