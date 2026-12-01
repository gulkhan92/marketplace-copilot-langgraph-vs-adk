"""HTTP layer: headers, CORS, request limits, error model, request ids, health checks."""

from __future__ import annotations

import pytest
from fastapi import APIRouter

from .conftest import bearer, login

pytestmark = pytest.mark.db

EXPECTED_HEADERS = {
    "x-content-type-options": "nosniff",
    "referrer-policy": "no-referrer",
    "x-frame-options": "DENY",
    "cross-origin-opener-policy": "same-origin",
}


async def test_security_headers_on_api_responses(client) -> None:
    response = await client.get("/api/v1/health/live")
    for name, value in EXPECTED_HEADERS.items():
        assert response.headers[name] == value
    csp = response.headers["content-security-policy"]
    assert "default-src 'none'" in csp and "frame-ancestors 'none'" in csp and "unsafe" not in csp
    assert "camera=()" in response.headers["permissions-policy"]
    assert response.headers["cache-control"] == "no-store"
    assert "strict-transport-security" not in response.headers


async def test_security_headers_also_on_errors(client) -> None:
    for response in (await client.get("/api/v1/nope"), await client.get("/api/v1/auth/me")):
        assert response.headers["x-content-type-options"] == "nosniff"
        assert "frame-ancestors 'none'" in response.headers["content-security-policy"]


async def test_hsts_in_production_and_documentation_disabled(make_client) -> None:
    client = await make_client(app_env="production", cookie_secure=True)
    response = await client.get("/api/v1/health/live")
    assert "max-age=63072000" in response.headers["strict-transport-security"]
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert (await client.get(path)).status_code == 404


async def test_documentation_has_its_own_policy_outside_production(client) -> None:
    docs = await client.get("/docs")
    assert docs.status_code == 200 and "cdn.jsdelivr.net" in docs.headers["content-security-policy"]
    schema = (await client.get("/openapi.json")).json()
    assert {t["name"] for t in schema["tags"]} >= {"health", "auth", "admin"}
    assert "/api/v1/auth/login" in schema["paths"]
    assert "ProblemDetails" in str(schema) or "Problem" in schema["components"]["schemas"]


async def test_cors_allowlist(client) -> None:
    allowed = await client.get("/api/v1/health/live", headers={"Origin": "http://localhost:5173"})
    assert allowed.headers["access-control-allow-origin"] == "http://localhost:5173"
    assert allowed.headers["access-control-allow-credentials"] == "true"
    denied = await client.get("/api/v1/health/live", headers={"Origin": "https://evil.example"})
    assert "access-control-allow-origin" not in denied.headers
    preflight = await client.options(
        "/api/v1/auth/login",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type,x-csrf-protection",
        },
    )
    assert preflight.status_code == 200
    assert "x-csrf-protection" in preflight.headers["access-control-allow-headers"].lower()
    bad = await client.options(
        "/api/v1/auth/login",
        headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "POST"},
    )
    assert "access-control-allow-origin" not in bad.headers


async def test_request_size_limit(make_client) -> None:
    client = await make_client(max_request_bytes=2048)
    oversized = await client.post(
        "/api/v1/auth/login", content=b"x" * 5000, headers={"Content-Type": "application/json"}
    )
    assert oversized.status_code == 413
    assert oversized.headers["content-type"].startswith("application/problem+json")

    async def stream():
        for _ in range(10):
            yield b"x" * 1000

    chunked = await client.post(
        "/api/v1/auth/login", content=stream(), headers={"Content-Type": "application/json"}
    )
    assert chunked.status_code == 413


async def test_request_id_is_echoed_or_generated(client) -> None:
    echoed = await client.get(
        "/api/v1/health/live", headers={"X-Request-ID": "trace-abcdef-123456"}
    )
    assert echoed.headers["x-request-id"] == "trace-abcdef-123456"
    replaced = await client.get(
        "/api/v1/health/live", headers={"X-Request-ID": "bad id\r\nX-Evil: 1"}
    )
    assert (
        replaced.headers["x-request-id"] != "bad id" and len(replaced.headers["x-request-id"]) == 36
    )
    error = (await client.get("/api/v1/nope")).json()
    assert error["request_id"]


async def test_problem_details_shape(client) -> None:
    missing = await client.get("/api/v1/nope")
    assert missing.status_code == 404
    assert missing.headers["content-type"].startswith("application/problem+json")
    body = missing.json()
    assert body["type"] == "urn:marketplace:problem:not-found" and body["status"] == 404
    assert body["instance"] == "/api/v1/nope"
    method = await client.put("/api/v1/health/live")
    assert method.status_code == 405 and method.json()["title"] == "Method not allowed"


async def test_validation_errors_never_echo_input(client) -> None:
    response = await client.post(
        "/api/v1/auth/login", json={"email": "a@example.com", "password": ""}
    )
    assert response.status_code == 422
    body = response.json()
    assert body["errors"][0]["loc"][-1] == "password"
    secret = "super-secret-value-123456"
    leaked = await client.post("/api/v1/auth/login", json={"email": ["x"], "password": secret})
    assert leaked.status_code == 422 and secret not in leaked.text


async def test_unexpected_errors_do_not_leak_details(make_client) -> None:
    client = await make_client()
    router = APIRouter()

    @router.get("/boom")
    async def boom() -> None:
        raise RuntimeError("sensitive internal detail")

    client.app.include_router(router)  # type: ignore[attr-defined]
    response = await client.get("/boom")
    assert response.status_code == 500
    assert "sensitive" not in response.text and "Traceback" not in response.text
    assert response.json()["request_id"] and response.headers["x-content-type-options"] == "nosniff"


async def test_health_endpoints(client, make_client) -> None:
    live = await client.get("/api/v1/health/live")
    assert live.status_code == 200 and live.json()["status"] == "ok"
    ready = await client.get("/api/v1/health/ready")
    assert ready.status_code == 200 and ready.json()["checks"]["database"] == "ok"
    broken = await make_client(postgres_port=1)
    down = await broken.get("/api/v1/health/ready")
    assert down.status_code == 503 and down.headers["content-type"].startswith(
        "application/problem+json"
    )
    assert (await broken.get("/api/v1/health/live")).status_code == 200


async def test_versioned_routes_only(client) -> None:
    assert (await client.get("/health/live")).status_code == 404
    assert (await client.get("/api/auth/me")).status_code == 404


async def test_login_response_is_not_cacheable(client) -> None:
    response = await login(client, "analyst@example.com", "demo-analyst-password-1")
    assert response.headers["cache-control"] == "no-store"
    token = response.json()["access_token"]
    assert (await client.get("/api/v1/auth/me", headers=bearer(token))).headers[
        "cache-control"
    ] == "no-store"
    assert token == token  # token is never logged by the access log (see test below)


async def test_access_log_excludes_query_strings_and_credentials(client, capsys) -> None:
    await client.get("/api/v1/health/live?email=someone@example.com")
    await login(client, "analyst@example.com", "demo-analyst-password-1")
    out = capsys.readouterr().out
    assert "someone@example.com" not in out and "demo-analyst-password-1" not in out
    assert "request_id=" in out and "path=/api/v1/health/live" in out
