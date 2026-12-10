"""Error model following RFC 7807 problem details."""

from __future__ import annotations

from typing import Any

import structlog
from agent_core.semantic import SemanticError
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from slowapi.errors import RateLimitExceeded
from starlette.exceptions import HTTPException as StarletteHTTPException

PROBLEM_CONTENT_TYPE = "application/problem+json"
PROBLEM_TYPE_PREFIX = "urn:marketplace:problem:"

log = structlog.get_logger(__name__)


class Problem(BaseModel):
    """Problem details object returned for every error response."""

    type: str = Field(examples=["urn:marketplace:problem:invalid-credentials"])
    title: str = Field(examples=["Invalid credentials"])
    status: int = Field(examples=[401])
    detail: str | None = Field(default=None, examples=["The email or password is incorrect."])
    instance: str | None = Field(default=None, examples=["/api/v1/auth/login"])
    request_id: str | None = Field(default=None, examples=["6f1c2a5e-9d3b-4a67-8c1e-0b2f4d7a9e11"])
    errors: list[dict[str, Any]] | None = None


class ProblemError(Exception):
    """Raise to return a problem response with a stable machine-readable slug."""

    def __init__(
        self,
        status: int,
        slug: str,
        title: str,
        detail: str | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(title)
        self.status = status
        self.slug = slug
        self.title = title
        self.detail = detail
        self.headers = headers or {}


def problem_response(
    request: Request,
    status: int,
    slug: str,
    title: str,
    detail: str | None = None,
    headers: dict[str, str] | None = None,
    errors: list[dict[str, Any]] | None = None,
) -> JSONResponse:
    body = Problem(
        type=f"{PROBLEM_TYPE_PREFIX}{slug}",
        title=title,
        status=status,
        detail=detail,
        instance=request.url.path,
        request_id=getattr(request.state, "request_id", None),
        errors=errors,
    ).model_dump(exclude_none=True)
    return JSONResponse(body, status_code=status, media_type=PROBLEM_CONTENT_TYPE, headers=headers)


# Reusable OpenAPI response documentation.
def problem_responses(*statuses: int) -> dict[int | str, dict[str, Any]]:
    descriptions = {
        400: "Malformed request",
        401: "Authentication required or failed",
        403: "Permission denied",
        404: "Resource not found",
        409: "Conflict",
        413: "Request body too large",
        422: "Validation error",
        429: "Too many requests",
        503: "Dependency unavailable",
    }
    return {
        s: {
            "model": Problem,
            "description": descriptions.get(s, "Error"),
            "content": {PROBLEM_CONTENT_TYPE: {}},
        }
        for s in statuses
    }


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(ProblemError)
    async def handle_problem(request: Request, exc: ProblemError) -> JSONResponse:
        return problem_response(request, exc.status, exc.slug, exc.title, exc.detail, exc.headers)

    @app.exception_handler(RequestValidationError)
    async def handle_validation(request: Request, exc: RequestValidationError) -> JSONResponse:
        # Input values are never echoed back: they may contain credentials.
        errors = [
            {"loc": [str(part) for part in err["loc"]], "msg": err["msg"], "type": err["type"]}
            for err in exc.errors()
        ]
        return problem_response(
            request,
            422,
            "validation-error",
            "Request validation failed",
            "One or more fields are invalid.",
            errors=errors,
        )

    @app.exception_handler(SemanticError)
    async def handle_semantic(request: Request, exc: SemanticError) -> JSONResponse:
        return problem_response(
            request, 422, "unsupported-query", "Unsupported metric query", str(exc)
        )

    @app.exception_handler(RateLimitExceeded)
    async def handle_rate_limit(request: Request, exc: RateLimitExceeded) -> JSONResponse:
        retry_after = 60
        limit = getattr(getattr(exc, "limit", None), "limit", None)
        if limit is not None and hasattr(limit, "get_expiry"):
            retry_after = int(limit.get_expiry())
        return problem_response(
            request,
            429,
            "rate-limited",
            "Too many requests",
            "The request rate limit was exceeded. Retry later.",
            headers={"Retry-After": str(retry_after)},
        )

    @app.exception_handler(StarletteHTTPException)
    async def handle_http(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        slug = {404: "not-found", 405: "method-not-allowed"}.get(exc.status_code, "http-error")
        title = {404: "Resource not found", 405: "Method not allowed"}.get(
            exc.status_code, "Request failed"
        )
        return problem_response(
            request,
            exc.status_code,
            slug,
            title,
            None,
            headers=dict(exc.headers) if exc.headers else None,
        )

    @app.exception_handler(Exception)
    async def handle_unexpected(request: Request, exc: Exception) -> JSONResponse:
        log.error("unhandled_exception", error_type=type(exc).__name__, exc_info=exc)
        return problem_response(
            request,
            500,
            "internal-error",
            "Internal server error",
            "An unexpected error occurred. Quote the request id when reporting it.",
        )
