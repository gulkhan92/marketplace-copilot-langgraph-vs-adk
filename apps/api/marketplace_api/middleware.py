"""Pure ASGI middleware: request context and access log, security headers, body size limit."""

from __future__ import annotations

import json
import re
import time
import uuid

import structlog
from agent_core.telemetry import registry, span, trace_id_var
from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from .errors import PROBLEM_CONTENT_TYPE, PROBLEM_TYPE_PREFIX
from .observability import parse_traceparent

log = structlog.get_logger("access")
_REQUEST_ID = re.compile(r"^[A-Za-z0-9._-]{8,64}$")

API_CSP = "default-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
# The interactive documentation pages need inline scripts and a CDN. They exist only when
# the documentation is enabled, which is never in production.
DOCS_CSP = (
    "default-src 'none'; script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
    "style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
    "img-src 'self' data: https://fastapi.tiangolo.com; connect-src 'self'; "
    "frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
)
DOCS_PATHS = ("/docs", "/redoc", "/docs/oauth2-redirect")


def _problem_bytes(
    status: int, slug: str, title: str, detail: str, path: str, rid: str | None
) -> bytes:
    body = {
        "type": f"{PROBLEM_TYPE_PREFIX}{slug}",
        "title": title,
        "status": status,
        "detail": detail,
        "instance": path,
    }
    if rid:
        body["request_id"] = rid
    return json.dumps(body).encode("utf-8")


async def _send_problem(
    send: Send, status: int, slug: str, title: str, detail: str, path: str, rid: str | None
) -> None:
    body = _problem_bytes(status, slug, title, detail, path, rid)
    await send(
        {
            "type": "http.response.start",
            "status": status,
            "headers": [
                (b"content-type", PROBLEM_CONTENT_TYPE.encode()),
                (b"content-length", str(len(body)).encode()),
            ],
        }
    )
    await send({"type": "http.response.body", "body": body})


def route_template(scope: Scope) -> str:
    """The matched route with its parameters named, for metric labels: `/reviews/{review_id}`
    instead of `/reviews/12`, so the label set stays small. Requests that match no route share
    one label. The router mounts the version prefix itself, so the template is built from the
    request path and the matched parameters."""
    if scope.get("route") is None:
        return "unmatched"
    values = {str(v): k for k, v in (scope.get("path_params") or {}).items()}
    segments = scope["path"].split("/")
    return "/".join("{" + values[seg] + "}" if seg in values else seg for seg in segments)


class RequestContextMiddleware:
    """Assigns a request id and a trace id, binds both to the log context, opens one span and
    writes one access record. Only the method, path (no query string), status and duration are
    logged. A valid W3C `traceparent` header sets the trace id, so a caller's trace continues."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = Headers(scope=scope)
        incoming = headers.get("x-request-id", "")
        request_id = incoming if _REQUEST_ID.match(incoming) else str(uuid.uuid4())
        trace_id = parse_traceparent(headers.get("traceparent", "")) or uuid.uuid4().hex
        scope.setdefault("state", {}).update(request_id=request_id, trace_id=trace_id)
        structlog.contextvars.clear_contextvars()
        structlog.contextvars.bind_contextvars(request_id=request_id, trace_id=trace_id)
        token = trace_id_var.set(trace_id)
        started = time.perf_counter()
        status = 500
        response_started = False

        async def send_wrapper(message: Message) -> None:
            nonlocal status, response_started
            if message["type"] == "http.response.start":
                status = message["status"]
                response_started = True
                out = MutableHeaders(scope=message)
                out["X-Request-ID"] = request_id
                out["X-Trace-ID"] = trace_id
            await send(message)

        with span(
            "http.request", **{"http.method": scope["method"], "request.id": request_id}
        ) as current:
            try:
                await self.app(scope, receive, send_wrapper)
            except Exception as exc:
                log.error("unhandled_exception", error_type=type(exc).__name__, exc_info=exc)
                if not response_started:
                    status = 500
                    await _send_problem(
                        send_wrapper,
                        500,
                        "internal-error",
                        "Internal server error",
                        "An unexpected error occurred. Quote the request id when reporting it.",
                        scope["path"],
                        request_id,
                    )
            finally:
                elapsed = time.perf_counter() - started
                route = route_template(scope)
                if current is not None:
                    current.set_attribute("http.route", route)
                    current.set_attribute("http.status_code", status)
                registry.inc(
                    "http_requests_total", method=scope["method"], route=route, status=str(status)
                )
                registry.observe(
                    "http_request_seconds", elapsed, method=scope["method"], route=route
                )
                log.info(
                    "request",
                    method=scope["method"],
                    path=scope["path"],
                    status=status,
                    duration_ms=round(elapsed * 1000, 1),
                )
                trace_id_var.reset(token)
                structlog.contextvars.clear_contextvars()


class SecurityHeadersMiddleware:
    def __init__(self, app: ASGIApp, production: bool = False, docs_enabled: bool = True) -> None:
        self.app = app
        self.production = production
        self.docs_enabled = docs_enabled

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        path = scope["path"]
        csp = DOCS_CSP if self.docs_enabled and path in DOCS_PATHS else API_CSP

        async def send_wrapper(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers["Content-Security-Policy"] = csp
                headers["X-Content-Type-Options"] = "nosniff"
                headers["Referrer-Policy"] = "no-referrer"
                headers["X-Frame-Options"] = "DENY"
                headers["Cross-Origin-Opener-Policy"] = "same-origin"
                headers["Cross-Origin-Resource-Policy"] = "same-site"
                headers["Permissions-Policy"] = (
                    "accelerometer=(), camera=(), geolocation=(), gyroscope=(), "
                    "magnetometer=(), microphone=(), payment=(), usb=()"
                )
                if path.startswith("/api/"):
                    headers.setdefault("Cache-Control", "no-store")
                if self.production:
                    headers["Strict-Transport-Security"] = "max-age=63072000; includeSubDomains"
            await send(message)

        await self.app(scope, receive, send_wrapper)


class BodySizeLimitMiddleware:
    def __init__(self, app: ASGIApp, max_bytes: int) -> None:
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        declared = Headers(scope=scope).get("content-length")
        if declared and declared.isdigit() and int(declared) > self.max_bytes:
            rid = scope.get("state", {}).get("request_id")
            await _send_problem(
                send,
                413,
                "payload-too-large",
                "Request body too large",
                f"The request body must not exceed {self.max_bytes} bytes.",
                scope["path"],
                rid,
            )
            return
        received = 0
        exceeded = False
        started = False

        async def limited_receive() -> Message:
            nonlocal received, exceeded
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > self.max_bytes:
                    exceeded = True
                    # Stop feeding the application. Its error response is replaced below.
                    return {"type": "http.disconnect"}
            return message

        async def limited_send(message: Message) -> None:
            nonlocal started
            if not exceeded or started:
                await send(message)
                return
            if message["type"] == "http.response.start":
                started = True
                rid = scope.get("state", {}).get("request_id")
                await _send_problem(
                    send,
                    413,
                    "payload-too-large",
                    "Request body too large",
                    f"The request body must not exceed {self.max_bytes} bytes.",
                    scope["path"],
                    rid,
                )

        await self.app(scope, limited_receive, limited_send)
