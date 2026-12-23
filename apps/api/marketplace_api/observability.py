"""Metrics endpoint and trace export. Both are optional and off until configured."""

from __future__ import annotations

import hmac
import re

import structlog
from agent_core.telemetry import registry, tracing_available
from fastapi import APIRouter, Request, Response

from .config import Settings

log = structlog.get_logger("observability")

registry.describe("http_requests_total", "counter", "HTTP requests by method, route and status.")
registry.describe("http_request_seconds", "histogram", "HTTP request duration by route.")
registry.describe("copilot_runs_total", "counter", "Copilot runs by framework, mode and status.")
registry.describe("copilot_run_seconds", "histogram", "Copilot run duration by framework.")

TRACEPARENT = re.compile(r"^00-([0-9a-f]{32})-([0-9a-f]{16})-[0-9a-f]{2}$")

router = APIRouter()


def parse_traceparent(value: str) -> str | None:
    """The trace id of a W3C `traceparent` header, or None when the header is not valid."""
    found = TRACEPARENT.match(value.strip().lower())
    if not found or set(found.group(1)) == {"0"} or set(found.group(2)) == {"0"}:
        return None
    return found.group(1)


def _gauges(request: Request) -> str:
    app = request.app
    gate = app.state.copilot.gate
    pool = app.state.db.engine.pool
    rows = [
        ("copilot_runs_running", "Copilot runs holding a slot.", gate.running),
        ("copilot_runs_waiting", "Copilot runs waiting for a slot.", gate.waiting),
        (
            "db_pool_checked_out",
            "Database connections in use.",
            getattr(pool, "checkedout", lambda: 0)(),
        ),
        (
            "response_cache_entries",
            "Entries in the analytics response cache.",
            len(app.state.response_cache),
        ),
    ]
    out: list[str] = []
    for name, text, value in rows:
        out += [f"# HELP {name} {text}", f"# TYPE {name} gauge", f"{name} {value}"]
    return "\n".join(out) + "\n"


@router.get("/metrics", include_in_schema=False)
async def metrics(request: Request) -> Response:
    """Prometheus text format. Disabled unless METRICS_ENABLED is set. When METRICS_TOKEN is set
    the request must carry it as a bearer token."""
    settings: Settings = request.app.state.settings
    if not settings.metrics_enabled:
        return Response(status_code=404)
    if settings.metrics_token:
        supplied = request.headers.get("authorization", "").removeprefix("Bearer ").strip()
        if not hmac.compare_digest(supplied.encode(), settings.metrics_token.encode()):
            return Response(status_code=401, headers={"WWW-Authenticate": "Bearer"})
    body = registry.render() + _gauges(request)
    return Response(body, media_type="text/plain; version=0.0.4; charset=utf-8")


def setup_tracing(settings: Settings) -> bool:
    """Exports spans over OTLP/HTTP when OTEL_EXPORTER_OTLP_ENDPOINT is set. Returns whether
    export is active. A missing package or a bad endpoint is logged and never stops the API."""
    endpoint = settings.otel_exporter_otlp_endpoint.strip()
    if not endpoint:
        return False
    if not tracing_available():
        log.warning("tracing_unavailable", reason="opentelemetry is not installed")
        return False
    try:
        from opentelemetry import trace
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor
    except ImportError as exc:
        log.warning("tracing_unavailable", reason=f"missing package: {exc.name}")
        return False
    provider = TracerProvider(
        resource=Resource.create({"service.name": settings.otel_service_name})
    )
    provider.add_span_processor(
        BatchSpanProcessor(OTLPSpanExporter(endpoint=_traces_url(endpoint)))
    )
    trace.set_tracer_provider(provider)
    log.info("tracing_enabled", endpoint=endpoint)
    return True


def _traces_url(endpoint: str) -> str:
    base = endpoint.rstrip("/")
    return base if base.endswith("/v1/traces") else f"{base}/v1/traces"
