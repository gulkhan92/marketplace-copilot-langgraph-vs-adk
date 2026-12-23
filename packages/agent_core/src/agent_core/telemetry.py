"""Telemetry shared by the agent core, both framework adapters and the API.

Three small pieces, none of which needs a service to run:

* `trace_id_var` carries the id of the current request. The API sets it, the log setup adds it to
  every record, and the database session name carries it, so one id finds the log lines, the
  spans and the database activity of a request.
* `span` opens an OpenTelemetry span when the `opentelemetry` package is installed, and does
  nothing otherwise. Exporting is configured by the API (OTLP over HTTP), not here.
* A process wide `registry` of counters and histograms, rendered in the Prometheus text format by
  the `/metrics` endpoint. LLM calls and tool calls are recorded here.

Attributes never carry question text, identifiers of people or SQL parameters. Tool and model
spans record names, sizes, durations and outcomes only.
"""

from __future__ import annotations

import bisect
import contextvars
import functools
import threading
import time
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from typing import Any, TypeVar

try:  # pragma: no cover - exercised by the tests only when the package is installed
    from opentelemetry import trace as _otel_trace
except ImportError:  # pragma: no cover
    _otel_trace = None

trace_id_var: contextvars.ContextVar[str | None] = contextvars.ContextVar("trace_id", default=None)

F = TypeVar("F", bound=Callable[..., Any])
_TRACER_NAME = "marketplace-copilot"


def tracing_available() -> bool:
    return _otel_trace is not None


def _clean(attributes: Mapping[str, Any]) -> dict[str, str | bool | int | float]:
    return {
        k: v for k, v in attributes.items() if isinstance(v, (str, bool, int, float)) and v != ""
    }


@contextmanager
def span(name: str, **attributes: Any) -> Iterator[Any]:
    """A span named `name`, or a no-op when OpenTelemetry is not installed. An exception raised
    inside is recorded on the span and re-raised."""
    if _otel_trace is None:
        yield None
        return
    tracer = _otel_trace.get_tracer(_TRACER_NAME)
    with tracer.start_as_current_span(name, attributes=_clean(attributes)) as current:
        yield current


def current_trace_id() -> str | None:
    """The trace id of the active span when there is one, else the request's own id."""
    if _otel_trace is not None:
        context = _otel_trace.get_current_span().get_span_context()
        if context.is_valid:
            return format(context.trace_id, "032x")
    return trace_id_var.get()


# Metrics --------------------------------------------------------------------------------------

LabelKey = tuple[tuple[str, str], ...]
DEFAULT_BUCKETS = (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0, 30.0, 120.0)


def _key(labels: Mapping[str, str]) -> LabelKey:
    return tuple(sorted(labels.items()))


def _escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace("\n", "\\n").replace('"', '\\"')


def _render_labels(key: LabelKey, extra: tuple[tuple[str, str], ...] = ()) -> str:
    pairs = [*key, *extra]
    return "{" + ",".join(f'{k}="{_escape(v)}"' for k, v in pairs) + "}" if pairs else ""


class Registry:
    """Counters and histograms with labels. Thread safe, because tools run in worker threads."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._help: dict[str, tuple[str, str]] = {}
        self._counters: dict[str, dict[LabelKey, float]] = {}
        self._hist: dict[str, dict[LabelKey, list[float]]] = {}
        self._buckets: dict[str, tuple[float, ...]] = {}

    def describe(self, name: str, kind: str, text: str) -> None:
        self._help[name] = (kind, text)

    def inc(self, name: str, amount: float = 1.0, **labels: str) -> None:
        with self._lock:
            series = self._counters.setdefault(name, {})
            key = _key(labels)
            series[key] = series.get(key, 0.0) + amount

    def observe(
        self,
        name: str,
        value: float,
        buckets: tuple[float, ...] = DEFAULT_BUCKETS,
        **labels: str,
    ) -> None:
        with self._lock:
            self._buckets.setdefault(name, buckets)
            bounds = self._buckets[name]
            series = self._hist.setdefault(name, {})
            key = _key(labels)
            # Layout: one slot per bucket, then the sum, then the count.
            slots = series.setdefault(key, [0.0] * (len(bounds) + 2))
            index = bisect.bisect_left(bounds, value)
            if index < len(bounds):
                slots[index] += 1
            slots[-2] += value
            slots[-1] += 1

    def value(self, name: str, **labels: str) -> float:
        with self._lock:
            return self._counters.get(name, {}).get(_key(labels), 0.0)

    def count(self, name: str, **labels: str) -> float:
        with self._lock:
            slots = self._hist.get(name, {}).get(_key(labels))
            return slots[-1] if slots else 0.0

    def reset(self) -> None:
        with self._lock:
            self._counters.clear()
            self._hist.clear()

    def render(self) -> str:
        """The Prometheus text exposition format, version 0.0.4."""
        lines: list[str] = []
        with self._lock:
            for name in sorted(self._counters):
                kind, text = self._help.get(name, ("counter", name))
                lines += [f"# HELP {name} {text}", f"# TYPE {name} {kind}"]
                for key, value in sorted(self._counters[name].items()):
                    lines.append(f"{name}{_render_labels(key)} {value:g}")
            for name in sorted(self._hist):
                _, text = self._help.get(name, ("histogram", name))
                lines += [f"# HELP {name} {text}", f"# TYPE {name} histogram"]
                bounds = self._buckets[name]
                for key, slots in sorted(self._hist[name].items()):
                    running = 0.0
                    for bound, hits in zip(bounds, slots, strict=False):
                        running += hits
                        lines.append(
                            f"{name}_bucket{_render_labels(key, (('le', f'{bound:g}'),))} {running:g}"
                        )
                    lines.append(
                        f"{name}_bucket{_render_labels(key, (('le', '+Inf'),))} {slots[-1]:g}"
                    )
                    lines.append(f"{name}_sum{_render_labels(key)} {slots[-2]:.6f}")
                    lines.append(f"{name}_count{_render_labels(key)} {slots[-1]:g}")
        return "\n".join(lines) + "\n"


registry = Registry()
registry.describe("llm_calls_total", "counter", "Language model calls by model and outcome.")
registry.describe("llm_tokens_total", "counter", "Language model tokens by model and direction.")
registry.describe("llm_call_seconds", "histogram", "Duration of language model calls.")
registry.describe("tool_calls_total", "counter", "Agent tool calls by tool and outcome.")
registry.describe("tool_call_seconds", "histogram", "Duration of agent tool calls.")


def record_llm(
    model: str, seconds: float, tokens_in: int = 0, tokens_out: int = 0, ok: bool = True
) -> None:
    outcome = "ok" if ok else "error"
    registry.inc("llm_calls_total", model=model, outcome=outcome)
    registry.observe("llm_call_seconds", seconds, model=model)
    if tokens_in:
        registry.inc("llm_tokens_total", tokens_in, model=model, direction="in")
    if tokens_out:
        registry.inc("llm_tokens_total", tokens_out, model=model, direction="out")


class InstrumentedChat:
    """Wraps any `ChatModel`: one span and one metric sample per call. Everything else passes
    through, so tests can still reach the wrapped stand-in (`calls`, `handler`)."""

    def __init__(self, inner: Any) -> None:
        object.__setattr__(self, "_inner", inner)

    @property
    def model(self) -> str:
        return str(getattr(self._inner, "model", "unknown"))

    def chat(self, messages: list[dict[str, Any]], **kwargs: Any) -> Any:
        started = time.perf_counter()
        with span("llm.chat", **{"llm.model": self.model, "llm.messages": len(messages)}) as s:
            try:
                response = self._inner.chat(messages, **kwargs)
            except Exception:
                record_llm(self.model, time.perf_counter() - started, ok=False)
                raise
            tokens_in = int(getattr(response, "tokens_in", 0) or 0)
            tokens_out = int(getattr(response, "tokens_out", 0) or 0)
            if s is not None:
                s.set_attribute("llm.tokens_in", tokens_in)
                s.set_attribute("llm.tokens_out", tokens_out)
                s.set_attribute("llm.tool_calls", len(getattr(response, "tool_calls", []) or []))
        record_llm(self.model, time.perf_counter() - started, tokens_in, tokens_out)
        return response

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)


def instrument_chat(llm: Any) -> Any:
    return llm if isinstance(llm, InstrumentedChat) else InstrumentedChat(llm)


def traced_tool(name: str) -> Callable[[F], F]:
    """Decorator for the agent tools: a span and a metric sample per call. The span records the
    tool name, the caller's role and the outcome, never the arguments."""

    def decorate(func: F) -> F:
        @functools.wraps(func)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            ctx = args[0] if args else kwargs.get("ctx")
            role = str(getattr(ctx, "role", "unknown"))
            started = time.perf_counter()
            outcome = "ok"
            with span("tool." + name, **{"tool.name": name, "user.role": role}) as s:
                try:
                    return func(*args, **kwargs)
                except Exception as exc:
                    outcome = "error"
                    if s is not None:
                        s.set_attribute("tool.error", type(exc).__name__)
                    raise
                finally:
                    elapsed = time.perf_counter() - started
                    registry.inc("tool_calls_total", tool=name, outcome=outcome)
                    registry.observe("tool_call_seconds", elapsed, tool=name)

        return wrapper  # type: ignore[return-value]

    return decorate
