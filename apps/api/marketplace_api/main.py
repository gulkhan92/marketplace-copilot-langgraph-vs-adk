"""FastAPI application factory."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import APIRouter, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from slowapi.middleware import SlowAPIMiddleware

from . import __version__
from .config import Settings, get_settings
from .db import Database
from .errors import install_error_handlers
from .logging_setup import configure_logging
from .middleware import BodySizeLimitMiddleware, RequestContextMiddleware, SecurityHeadersMiddleware
from .rate_limit import configure_login_limit, limiter
from .routers import admin, auth, health, scope
from .security.throttle import LoginThrottle

TAGS = [
    {"name": "health", "description": "Liveness and readiness probes."},
    {"name": "auth", "description": "Sign in, token refresh, sign out and the current user."},
    {"name": "data scope", "description": "Rows visible to the caller under Row Level Security."},
    {"name": "admin", "description": "User management and the audit log (administrators only)."},
]

DESCRIPTION = (
    "API of the Marketplace Intelligence Copilot. Authenticated endpoints expect the header "
    "`Authorization: Bearer <access token>`. Errors use RFC 7807 problem details "
    "(`application/problem+json`)."
)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level, json_output=settings.is_production)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        yield
        await app.state.db.dispose()

    app = FastAPI(
        title="Marketplace Intelligence Copilot API",
        version=__version__,
        description=DESCRIPTION,
        openapi_tags=TAGS,
        docs_url="/docs" if settings.docs_enabled else None,
        redoc_url="/redoc" if settings.docs_enabled else None,
        openapi_url="/openapi.json" if settings.docs_enabled else None,
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.db = Database(settings.database_url(), settings.db_pool_size)
    app.state.throttle = LoginThrottle(
        settings.login_free_attempts,
        settings.login_backoff_base_seconds,
        settings.login_backoff_max_seconds,
    )
    app.state.limiter = limiter
    limiter.enabled = settings.rate_limit_enabled
    configure_login_limit(settings.login_rate_limit)

    install_error_handlers(app)

    v1 = APIRouter(prefix="/api/v1")
    v1.include_router(health.router)
    v1.include_router(auth.router)
    v1.include_router(scope.router)
    v1.include_router(admin.router)
    app.include_router(v1)

    # Added last runs first: security headers, request context, CORS, rate limit, body limit.
    app.add_middleware(BodySizeLimitMiddleware, max_bytes=settings.max_request_bytes)
    app.add_middleware(SlowAPIMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-CSRF-Protection", "X-Request-ID"],
        expose_headers=["X-Request-ID", "Retry-After"],
        max_age=600,
    )
    app.add_middleware(RequestContextMiddleware)
    app.add_middleware(
        SecurityHeadersMiddleware,
        production=settings.is_production,
        docs_enabled=settings.docs_enabled,
    )
    return app
