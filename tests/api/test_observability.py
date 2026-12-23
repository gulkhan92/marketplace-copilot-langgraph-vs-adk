"""Observability and resilience: trace ids, structured logs, metrics, spans, model server status,
startup checks and timeouts."""

from __future__ import annotations

import json
import re

import pytest
from agent_core import telemetry
from agent_core.llm import LLMResponse
from agent_core.telemetry import Registry, trace_id_var
from marketplace_api import startup
from marketplace_api.config import Settings
from marketplace_api.copilot.engines import CopilotEngines, LlmHealth
from marketplace_api.db import Database, apply_scope
from marketplace_api.logging_setup import configure_logging
from marketplace_api.observability import parse_traceparent, setup_tracing
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from . import test_copilot
from .conftest import bearer, make_settings, token_for
from .test_copilot import CHAT, QUESTION, agent_env, stand_in_engines

make_copilot_client = test_copilot.make_copilot_client  # the fixture of the copilot tests
HEX32 = re.compile(r"^[0-9a-f]{32}$")
TRACEPARENT = "00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01"


# Trace ids ------------------------------------------------------------------------------------


def test_traceparent_parsing() -> None:
    assert parse_traceparent(TRACEPARENT) == "4bf92f3577b34da6a3ce929d0e0e4736"
    assert parse_traceparent(TRACEPARENT.upper()) == "4bf92f3577b34da6a3ce929d0e0e4736"
    assert parse_traceparent("00-" + "0" * 32 + "-00f067aa0ba902b7-01") is None
    assert parse_traceparent("00-4bf92f3577b34da6a3ce929d0e0e4736-" + "0" * 16 + "-01") is None
    for bad in (
        "",
        "garbage",
        "01-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01",
        "00-x-y-z",
    ):
        assert parse_traceparent(bad) is None


async def test_every_response_carries_request_and_trace_ids(client) -> None:
    response = await client.get("/api/v1/health/live")
    assert HEX32.match(response.headers["x-trace-id"])
    assert response.headers["x-request-id"]


async def test_a_valid_traceparent_continues_the_callers_trace(client) -> None:
    response = await client.get("/api/v1/health/live", headers={"traceparent": TRACEPARENT})
    assert response.headers["x-trace-id"] == "4bf92f3577b34da6a3ce929d0e0e4736"


async def test_an_invalid_traceparent_is_replaced(client) -> None:
    response = await client.get("/api/v1/health/live", headers={"traceparent": "not-a-header"})
    assert HEX32.match(response.headers["x-trace-id"])


async def test_error_responses_keep_the_trace_id(client) -> None:
    response = await client.get("/api/v1/analytics/kpis")
    assert response.status_code == 401
    assert HEX32.match(response.headers["x-trace-id"])


# Logs -----------------------------------------------------------------------------------------


def _json_lines(text_: str) -> list[dict]:
    out = []
    for line in text_.splitlines():
        try:
            out.append(json.loads(line))
        except ValueError:
            continue
    return out


def test_structured_and_standard_library_records_carry_the_trace_id(capsys) -> None:
    import logging

    import structlog

    configure_logging("INFO", json_output=True)
    token = trace_id_var.set("a" * 32)
    try:
        structlog.get_logger("test").info("from_structlog", detail=1)
        logging.getLogger("some.library").warning("from the standard library")
    finally:
        trace_id_var.reset(token)
    records = _json_lines(capsys.readouterr().out)
    by_event = {r["event"]: r for r in records}
    assert by_event["from_structlog"]["trace_id"] == "a" * 32
    assert by_event["from the standard library"]["trace_id"] == "a" * 32
    assert by_event["from the standard library"]["level"] == "warning"


async def test_the_access_record_has_the_trace_id_and_no_query_string(client, capsys) -> None:
    configure_logging("INFO", json_output=True)
    await client.get("/api/v1/health/live?secret=abc", headers={"traceparent": TRACEPARENT})
    access = [r for r in _json_lines(capsys.readouterr().out) if r["event"] == "request"]
    assert access and access[-1]["trace_id"] == "4bf92f3577b34da6a3ce929d0e0e4736"
    assert "secret" not in json.dumps(access[-1])


# Metrics registry -----------------------------------------------------------------------------


def test_registry_renders_prometheus_text() -> None:
    reg = Registry()
    reg.describe("jobs_total", "counter", "Jobs.")
    reg.describe("job_seconds", "histogram", "Job time.")
    reg.inc("jobs_total", kind="a")
    reg.inc("jobs_total", 2, kind="a")
    reg.inc("jobs_total", kind='we"ird\nlabel')
    for value in (0.003, 0.04, 0.04, 7.0, 500.0):
        reg.observe("job_seconds", value, kind="a")
    out = reg.render()
    assert "# TYPE jobs_total counter" in out and "# TYPE job_seconds histogram" in out
    assert 'jobs_total{kind="a"} 3' in out
    assert 'kind="we\\"ird\\nlabel"' in out
    assert 'job_seconds_bucket{kind="a",le="0.005"} 1' in out
    assert 'job_seconds_bucket{kind="a",le="0.05"} 3' in out
    assert 'job_seconds_bucket{kind="a",le="10"} 4' in out
    assert 'job_seconds_bucket{kind="a",le="+Inf"} 5' in out
    assert 'job_seconds_count{kind="a"} 5' in out
    assert reg.value("jobs_total", kind="a") == 3 and reg.count("job_seconds", kind="a") == 5


async def test_metrics_are_off_by_default(client) -> None:
    assert (await client.get("/metrics")).status_code == 404


async def test_metrics_require_the_token_when_one_is_set(make_client) -> None:
    client = await make_client(metrics_enabled=True, metrics_token="m" * 20)
    assert (await client.get("/metrics")).status_code == 401
    assert (await client.get("/metrics", headers=bearer("wrong"))).status_code == 401
    assert (await client.get("/metrics", headers=bearer("m" * 20))).status_code == 200


async def test_metrics_list_requests_by_route_template(make_client) -> None:
    client = await make_client(metrics_enabled=True)
    await client.get("/api/v1/health/live")
    await client.get("/api/v1/health/live?x=1")
    await client.get("/api/v1/no/such/route/12345")
    body = (await client.get("/metrics")).text
    assert 'http_requests_total{method="GET",route="/api/v1/health/live",status="200"}' in body
    assert 'route="unmatched"' in body and "12345" not in body
    assert "http_request_seconds_bucket" in body
    assert "# TYPE copilot_runs_running gauge" in body and "db_pool_checked_out" in body
    await client.get("/api/v1/auth/me", headers={"Authorization": "Bearer x"})
    other = await make_client(metrics_enabled=True)
    assert 'route="/api/v1/reviews/{review_id}/translate"' not in (await other.get("/metrics")).text


async def test_the_metrics_route_is_not_in_the_openapi_document(client) -> None:
    assert "/metrics" not in (await client.get("/openapi.json")).json()["paths"]


def test_metrics_in_production_need_a_token() -> None:
    with pytest.raises(ValueError, match="METRICS_TOKEN"):
        make_settings(app_env="production", cookie_secure=True, metrics_enabled=True)


# Spans ----------------------------------------------------------------------------------------


@pytest.fixture
def spans():
    pytest.importorskip("opentelemetry.sdk.trace")
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    # The global provider can be set once per process, so the tests use their own tracer.
    original = telemetry._otel_trace.get_tracer
    telemetry._otel_trace.get_tracer = lambda name, *a, **k: provider.get_tracer(name)  # type: ignore[assignment]
    yield exporter
    telemetry._otel_trace.get_tracer = original  # type: ignore[assignment]


def test_a_tool_call_makes_a_span_without_its_arguments(spans, warehouse) -> None:
    env = agent_env()
    from agent_core.schemas import RunContext
    from agent_core.tools import run_metric_query

    run_metric_query(RunContext(role="analyst"), {"metrics": ["orders"]}, env)
    finished = [s for s in spans.get_finished_spans() if s.name == "tool.run_metric_query"]
    assert finished
    attrs = dict(finished[0].attributes)
    assert attrs == {"tool.name": "run_metric_query", "user.role": "analyst"}


def test_a_failing_tool_records_the_error_type(spans, warehouse) -> None:
    env = agent_env()
    from agent_core.schemas import RunContext
    from agent_core.tools import ToolError, run_guarded_sql

    with pytest.raises(ToolError):
        run_guarded_sql(RunContext(role="analyst"), "DROP TABLE core.fact_orders", env)
    span = next(s for s in spans.get_finished_spans() if s.name == "tool.run_guarded_sql")
    assert span.attributes["tool.error"] == "ToolError"
    assert (
        telemetry.registry.value("tool_calls_total", tool="run_guarded_sql", outcome="error") >= 1
    )


def test_a_model_call_makes_a_span_and_counts_tokens(spans) -> None:
    class Model:
        model = "demo-model"

        def chat(self, messages, **kwargs):  # noqa: ANN001, ANN201
            return LLMResponse(text="hi", tokens_in=11, tokens_out=3)

    before = telemetry.registry.value("llm_tokens_total", model="demo-model", direction="in")
    reply = telemetry.instrument_chat(Model()).chat(
        [{"role": "user", "content": "secret question"}]
    )
    assert reply.text == "hi"
    span = next(s for s in spans.get_finished_spans() if s.name == "llm.chat")
    assert span.attributes["llm.tokens_in"] == 11 and "secret question" not in str(span.attributes)
    assert (
        telemetry.registry.value("llm_tokens_total", model="demo-model", direction="in")
        == before + 11
    )


def test_a_failing_model_call_is_counted_and_raised() -> None:
    class Broken:
        model = "broken-model"

        def chat(self, messages, **kwargs):  # noqa: ANN001, ANN201
            raise RuntimeError("down")

    with pytest.raises(RuntimeError):
        telemetry.instrument_chat(Broken()).chat([])
    assert telemetry.registry.value("llm_calls_total", model="broken-model", outcome="error") == 1


def test_instrumenting_twice_does_not_nest() -> None:
    class Model:
        model = "m"

    once = telemetry.instrument_chat(Model())
    assert telemetry.instrument_chat(once) is once


def test_trace_export_without_an_endpoint_or_package_never_raises() -> None:
    assert setup_tracing(make_settings()) is False
    # With an endpoint it either starts or reports that a package is missing; it never raises.
    assert setup_tracing(make_settings(otel_exporter_otlp_endpoint="http://localhost:4318")) in (
        True,
        False,
    )


# Model server status --------------------------------------------------------------------------


def engines_with(status: str, detail: str | None = None) -> CopilotEngines:
    base = stand_in_engines()

    async def probe(timeout: float) -> LlmHealth:
        return LlmHealth(status, detail)  # type: ignore[arg-type]

    return CopilotEngines(base._factories, model_name="stand-in", probe=probe)


async def test_status_reports_an_unprobed_stand_in_as_available(make_copilot_client) -> None:
    client = await make_copilot_client()
    token = await token_for(client, "analyst")
    body = (await client.get("/api/v1/copilot/status", headers=bearer(token))).json()
    assert body["available"] is True and body["llm"]["status"] == "unchecked"
    assert body["frameworks"] == ["langgraph", "adk"]
    assert body["queue"] == {"running": 0, "waiting": 0, "max_concurrent": 1, "max_queue": 8}


async def test_status_requires_the_copilot_permission(make_copilot_client) -> None:
    client = await make_copilot_client()
    assert (await client.get("/api/v1/copilot/status")).status_code == 401
    viewer = await token_for(client, "viewer")
    assert (await client.get("/api/v1/copilot/status", headers=bearer(viewer))).status_code == 403


async def test_a_down_model_server_gives_a_clear_503_and_stores_nothing(
    make_copilot_client,
) -> None:
    client = await make_copilot_client(engines_with("down", "The model server is not reachable."))
    token = await token_for(client, "analyst")

    listing = "/api/v1/copilot/conversations"
    stored = len((await client.get(listing, headers=bearer(token))).json()["conversations"])

    status = (await client.get("/api/v1/copilot/status", headers=bearer(token))).json()
    assert status["available"] is False and status["llm"]["status"] == "down"

    for path, body in (
        (CHAT, {"message": QUESTION, "framework": "adk", "mode": "A"}),
        ("/api/v1/copilot/compare", {"message": QUESTION, "mode": "A"}),
    ):
        response = await client.post(path, headers=bearer(token), json=body)
        assert response.status_code == 503, path
        assert response.headers["content-type"].startswith("application/problem+json")
        assert response.json()["type"].endswith("llm-unavailable")
        assert response.headers["retry-after"] == "15"
        assert "Dashboards" in response.json()["detail"]
    after = (await client.get(listing, headers=bearer(token))).json()["conversations"]
    assert len(after) == stored  # a refused question creates no conversation


async def test_dashboards_and_readiness_work_while_the_model_server_is_down(
    make_copilot_client,
) -> None:
    client = await make_copilot_client(engines_with("down", "unreachable"))
    token = await token_for(client, "analyst")
    kpis = await client.get("/api/v1/analytics/kpis", headers=bearer(token))
    assert kpis.status_code == 200
    ready = await client.get("/api/v1/health/ready")
    assert ready.status_code == 200 and ready.json()["checks"]["llm"] == "down"
    assert (await client.get("/api/v1/health/live")).status_code == 200


async def test_the_probe_result_is_cached_and_a_failing_probe_means_down() -> None:
    calls = 0

    async def probe(timeout: float) -> LlmHealth:
        nonlocal calls
        calls += 1
        raise OSError("boom")

    engines = CopilotEngines({"langgraph": None}, probe=probe)  # type: ignore[dict-item]
    first = await engines.health(ttl=60)
    second = await engines.health(ttl=60)
    assert first.status == "down" and "OSError" in (first.detail or "")
    assert second is first and calls == 1
    await engines.health(ttl=0)
    assert calls == 2


def test_the_model_server_probe_classifies_answers() -> None:
    from marketplace_api.copilot import engines as module

    assert module._fetch_models("file:///etc/passwd", 1).status == "down"
    assert module._fetch_models("http://127.0.0.1:9/v1/models", 0.5).status == "down"


# Startup checks and timeouts ------------------------------------------------------------------


async def test_startup_checks_pass_on_a_migrated_database(client) -> None:
    checks = {c.name: c for c in await startup.run_checks(client.app)}
    assert checks["database"].ok and checks["schema"].ok
    assert checks["llm_server"].required is False


async def test_a_production_start_stops_when_the_database_is_unreachable(make_client) -> None:
    client = await make_client(
        app_env="production", cookie_secure=True, postgres_port=1, db_connect_timeout_seconds=1
    )
    with pytest.raises(startup.StartupError, match="database"):
        await startup.enforce(client.app)


async def test_a_development_start_logs_the_problem_and_goes_on(make_client) -> None:
    client = await make_client(postgres_port=1, db_connect_timeout_seconds=1)
    checks = await startup.enforce(client.app)
    assert [c.name for c in checks if not c.ok and c.required] == ["database"]


async def test_the_lifespan_runs_the_checks(make_client) -> None:
    client = await make_client()
    async with client.app.router.lifespan_context(client.app):
        pass


async def test_a_statement_that_runs_too_long_is_cancelled_by_the_server() -> None:
    s = make_settings()
    db = Database(s.database_url(), 2, statement_timeout_ms=200)
    try:
        async with db.sessionmaker() as session:
            assert (await session.execute(text("SHOW statement_timeout"))).scalar_one() == "200ms"
            with pytest.raises(DBAPIError, match="statement timeout"):
                await session.execute(text("SELECT pg_sleep(2)"))
    finally:
        await db.dispose()


async def test_the_session_name_carries_the_trace_id() -> None:
    s = make_settings()
    db = Database(s.database_url(), 2)
    token = trace_id_var.set("b" * 32)
    try:
        async with db.scoped("analyst", None) as session:
            name = (await session.execute(text("SHOW application_name"))).scalar_one()
        async with db.sessionmaker() as session:
            after = (await session.execute(text("SHOW application_name"))).scalar_one()
    finally:
        trace_id_var.reset(token)
        await db.dispose()
    assert name == "marketplace-api trace=" + "b" * 32
    assert after == "marketplace-api"  # the transaction local name does not leak to the pool


async def test_slow_statements_are_logged_without_parameters(capsys) -> None:
    configure_logging("INFO", json_output=True)
    s = make_settings()
    db = Database(s.database_url(), 2, slow_query_ms=20)
    try:
        async with db.sessionmaker() as session:
            await session.execute(text("SELECT pg_sleep(0.1), :secret"), {"secret": "hunter2"})
    finally:
        await db.dispose()
    out = capsys.readouterr().out
    slow = [r for r in _json_lines(out) if r["event"] == "slow_query"]
    assert slow and slow[0]["duration_ms"] >= 20
    assert "hunter2" not in out and "pg_sleep" in slow[0]["statement"]


async def test_apply_scope_without_a_trace_still_names_the_session() -> None:
    s = make_settings()
    db = Database(s.database_url(), 2)
    try:
        async with db.sessionmaker() as session, session.begin():
            await apply_scope(session, "analyst", None)
            name = (await session.execute(text("SHOW application_name"))).scalar_one()
    finally:
        await db.dispose()
    assert name == "marketplace-api"


def test_settings_reject_bad_timeouts() -> None:
    with pytest.raises(ValueError):
        Settings(
            jwt_secret="x" * 32, audit_hash_key="y" * 32, db_statement_timeout_ms=1, app_env="test"
        )


async def test_a_cancelled_statement_is_a_504_problem_not_a_500(make_client) -> None:
    client = await make_client(db_statement_timeout_ms=150)

    @client.app.get("/_slow")  # type: ignore[attr-defined]
    async def slow() -> dict:
        async with client.app.state.db.sessionmaker() as session:  # type: ignore[attr-defined]
            await session.execute(text("SELECT pg_sleep(2)"))
        return {}

    response = await client.get("/_slow")
    assert response.status_code == 504
    assert response.headers["content-type"].startswith("application/problem+json")
    body = response.json()
    assert body["type"].endswith("query-timeout") and body["request_id"]
    assert "pg_sleep" not in response.text


async def test_an_unreachable_database_is_a_503_problem(make_client) -> None:
    client = await make_client(postgres_port=1, db_connect_timeout_seconds=1)

    @client.app.get("/_down")  # type: ignore[attr-defined]
    async def down() -> dict:
        async with client.app.state.db.sessionmaker() as session:  # type: ignore[attr-defined]
            await session.execute(text("SELECT 1"))
        return {}

    response = await client.get("/_down")
    assert response.status_code == 503, response.text
    assert response.json()["type"].endswith("dependency-unavailable")
    assert response.headers["retry-after"] == "5"
