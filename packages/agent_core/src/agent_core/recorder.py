"""Collects the trace and the metrics of one run: latency per step, time to first token, tokens,
tool calls, retries, fallbacks and errors."""

from __future__ import annotations

import time
from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from .schemas import TraceEvent


class RunRecorder:
    def __init__(self) -> None:
        self.events: list[TraceEvent] = []
        self.counters: Counter[str] = Counter()
        self.step_ms: dict[str, float] = {}
        self.ttft_ms: list[float] = []
        self._started = time.perf_counter()

    def add(
        self,
        type_: str,
        name: str,
        *,
        duration_ms: float = 0.0,
        tokens_in: int = 0,
        tokens_out: int = 0,
        ok: bool = True,
        **detail: Any,
    ) -> TraceEvent:
        event = TraceEvent(
            seq=len(self.events) + 1,
            type=type_,  # type: ignore[arg-type]
            name=name,
            duration_ms=round(duration_ms, 2),
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            ok=ok,
            detail={k: _short(v) for k, v in detail.items()},
        )
        self.events.append(event)
        self.step_ms[name] = self.step_ms.get(name, 0.0) + duration_ms
        self.counters["tokens_in"] += tokens_in
        self.counters["tokens_out"] += tokens_out
        if type_ == "llm":
            self.counters["llm_calls"] += 1
        if type_ == "tool":
            self.counters["tool_calls"] += 1
        if type_ == "fallback":
            self.counters["fallbacks"] += 1
        if not ok:
            self.counters["errors"] += 1
        return event

    def retry(self, name: str) -> None:
        self.counters["retries"] += 1
        self.add("error", f"retry:{name}", ok=True)

    @contextmanager
    def timed(self, type_: str, name: str, **detail: Any) -> Iterator[dict[str, Any]]:
        """Times a block. The block may add keys to the yielded dict, recorded as detail."""
        extra: dict[str, Any] = {}
        started = time.perf_counter()
        ok = True
        try:
            yield extra
        except Exception:
            ok = False
            raise
        finally:
            self.add(
                type_,
                name,
                duration_ms=(time.perf_counter() - started) * 1000,
                ok=ok,
                **{**detail, **extra},
            )

    def summary(self) -> dict[str, Any]:
        return {
            "total_ms": round((time.perf_counter() - self._started) * 1000, 1),
            "step_ms": {k: round(v, 1) for k, v in self.step_ms.items()},
            "ttft_ms": round(sum(self.ttft_ms) / len(self.ttft_ms), 1) if self.ttft_ms else None,
            "tokens_in": self.counters["tokens_in"],
            "tokens_out": self.counters["tokens_out"],
            "llm_calls": self.counters["llm_calls"],
            "tool_calls": self.counters["tool_calls"],
            "retries": self.counters["retries"],
            "fallbacks": self.counters["fallbacks"],
            "errors": self.counters["errors"],
        }


def summarize_events(
    events: list[TraceEvent], total_ms: float, ttft_ms: list[float] | None = None
) -> dict[str, Any]:
    """The run summary computed from a normalized trace alone, so every framework reports the
    same metrics from the same events."""
    counters: Counter[str] = Counter()
    step_ms: dict[str, float] = {}
    for e in events:
        step_ms[e.name] = step_ms.get(e.name, 0.0) + e.duration_ms
        counters["tokens_in"] += e.tokens_in
        counters["tokens_out"] += e.tokens_out
        if e.type in ("llm", "tool", "fallback"):
            counters[
                {"llm": "llm_calls", "tool": "tool_calls", "fallback": "fallbacks"}[e.type]
            ] += 1
        if e.name.startswith("retry:"):
            counters["retries"] += 1
        if not e.ok:
            counters["errors"] += 1
    return {
        "total_ms": round(total_ms, 1),
        "step_ms": {k: round(v, 1) for k, v in step_ms.items()},
        "ttft_ms": round(sum(ttft_ms) / len(ttft_ms), 1) if ttft_ms else None,
        **{
            k: counters[k]
            for k in (
                "tokens_in",
                "tokens_out",
                "llm_calls",
                "tool_calls",
                "retries",
                "fallbacks",
                "errors",
            )
        },
    }


def _short(value: Any, limit: int = 300) -> Any:
    if isinstance(value, str) and len(value) > limit:
        return value[:limit] + "..."
    return value
