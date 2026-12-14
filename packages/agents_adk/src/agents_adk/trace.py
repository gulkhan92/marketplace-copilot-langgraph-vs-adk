"""Maps ADK events to the normalized events every framework adapter emits.

Sources of trace events:
  * function and BaseNode nodes attach the shared trace (guard, plan, tool-free steps, fallbacks,
    verify) in `Event.custom_metadata["trace"]`;
  * model events (`author` is an agent, content from the model, `usage_metadata`) become `llm`
    events, with the model latency when the adapter reports it and the gap since the previous
    event otherwise;
  * a function response becomes a `tool` event whose duration is the gap since the matching
    function call event; a response carrying an `error` key is a failed tool call;
  * the approval answer of a person becomes a `guard` event.
The node comes from `Event.node_info.path` (for example `copilot_a@1/dispatch@1/analytics_t1@1`)."""

from __future__ import annotations

import re
from typing import Any

from agent_core.schemas import TraceEvent
from google.adk.events.event import Event

REQUEST_INPUT = "adk_request_input"
REQUEST_CONFIRMATION = "adk_request_confirmation"
APPROVAL_PENDING = "This tool call requires approval by an admin."
SKIP_TOOLS = {REQUEST_INPUT, REQUEST_CONFIRMATION, "finish_task"}
_SUFFIX = re.compile(r"_t\d+$")


def node_of(event: Event) -> str:
    path = (event.node_info.path or "") if event.node_info else ""
    return path.rsplit("/", 1)[-1].split("@", 1)[0] if path else event.author


def step_name(agent: str) -> str:
    return _SUFFIX.sub("", agent)


def interrupt_payload(call: Any) -> dict[str, Any] | None:
    """The normalized payload of a request for human input, or None for other calls."""
    args = dict(call.args or {})
    if call.name == REQUEST_INPUT:
        payload = args.get("payload") or {}
        return (
            payload if payload.get("type") else {"type": "input", "question": args.get("message")}
        )
    if call.name == REQUEST_CONFIRMATION:
        original = args.get("originalFunctionCall") or args.get("original_function_call") or {}
        tool_args = original.get("args") or {}
        confirmation = args.get("toolConfirmation") or args.get("tool_confirmation") or {}
        carried = confirmation.get("payload") or {}
        if carried.get("type"):
            return {**carried, "tool": original.get("name")}
        return {
            "type": "sql_approval",
            "tool": original.get("name"),
            "sql": tool_args.get("sql"),
            "approver_role": "admin",
        }
    return None


class EventNormalizer:
    """Stateful: numbers the trace and remembers call times to time the tool responses."""

    def __init__(self) -> None:
        self.seq = 0
        self.events: list[TraceEvent] = []
        self._call_ts: dict[str, float] = {}
        self._last_ts: float | None = None
        self._seen_nodes: set[str] = set()

    def _add(self, type_: str, name: str, node: str, **kw: Any) -> TraceEvent:
        self.seq += 1
        detail = {**kw.pop("detail", {}), "node": node}
        event = TraceEvent(seq=self.seq, type=type_, name=name, detail=detail, **kw)  # type: ignore[arg-type]
        self.events.append(event)
        return event

    def feed(self, event: Event) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        node = node_of(event)
        path = (event.node_info.path or "") if event.node_info else ""
        if path and path not in self._seen_nodes and event.author != "user":
            self._seen_nodes.add(path)
            out.append({"type": "progress", "event": "step_started", "node": node})
        gap = (event.timestamp - self._last_ts) * 1000 if self._last_ts is not None else 0.0
        self._last_ts = event.timestamp
        meta = event.custom_metadata or {}

        for raw in meta.get("trace", []):
            self.seq += 1
            traced = TraceEvent.model_validate(
                {**raw, "seq": self.seq, "detail": {**raw.get("detail", {}), "node": node}}
            )
            self.events.append(traced)
            out.append({"type": "trace", "event": traced})

        calls = event.get_function_calls() if event.content else []
        responses = event.get_function_responses() if event.content else []
        for call in calls:
            if call.name in (REQUEST_INPUT, REQUEST_CONFIRMATION):
                payload = interrupt_payload(call)
                out.append({"type": "interrupt", "id": call.id, "payload": payload})
            elif call.id:
                self._call_ts[call.id] = event.timestamp
        for response in responses:
            if response.name in SKIP_TOOLS:
                continue
            started = self._call_ts.pop(response.id, None) if response.id else None
            body = response.response or {}
            if body.get("error") == APPROVAL_PENDING:
                continue  # the run is paused for a person; the tool has not run
            traced = self._add(
                "tool",
                response.name or "tool",
                node,
                duration_ms=round((event.timestamp - started) * 1000, 2) if started else 0.0,
                ok="error" not in body,
                detail={"error": str(body["error"])[:200]} if "error" in body else {},
            )
            out.append({"type": "trace", "event": traced})

        usage = event.usage_metadata
        if (
            event.author not in ("user", "")
            and usage is not None
            and event.content
            and not responses
        ):
            latency = meta.get("latency_ms")
            traced = self._add(
                "llm",
                step_name(event.author),
                node,
                duration_ms=float(latency) if latency is not None else round(max(gap, 0.0), 2),
                tokens_in=int(usage.prompt_token_count or 0),
                tokens_out=int(usage.candidates_token_count or 0),
                detail={"calls": [c.name for c in calls]} if calls else {},
            )
            out.append({"type": "trace", "event": traced})

        approval = (event.actions.state_delta or {}).get("approval") if event.actions else None
        if approval:
            traced = self._add(
                "guard",
                "sql_approval",
                node,
                ok=bool(approval.get("approved")),
                detail={"approver": str(approval.get("approver", ""))},
            )
            out.append({"type": "trace", "event": traced})
        return out
