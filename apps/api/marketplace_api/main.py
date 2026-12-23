"""FastAPI application factory."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from agent_core.semantic import SemanticLayer
from fastapi import APIRouter, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from slowapi.middleware import SlowAPIMiddleware

from . import __version__, startup
from .analytics.cache import ResponseCache
from .analytics.engine import MetricEngine
from .analytics.reviews import EmbeddingService
from .analytics.translate import LocalModelTranslator
from .config import Settings, get_settings
from .copilot.engines import CopilotEngines
from .copilot.gate import UserRateLimiter
from .copilot.service import CopilotState
from .db import Database
from .errors import install_error_handlers
from .lab.jobs import JobRegistry
from .logging_setup import configure_logging
from .middleware import BodySizeLimitMiddleware, RequestContextMiddleware, SecurityHeadersMiddleware
from .observability import router as metrics_router
from .observability import setup_tracing
from .rate_limit import (
    configure_contact_limit,
    configure_login_limit,
    configure_public_limit,
    limiter,
)
from .routers import (
    account,
    admin,
    analytics,
    auth,
    contact,
    copilot,
    exports,
    health,
    lab,
    meta,
    reviews,
    saved_views,
    scope,
)
from .security.throttle import LoginThrottle

TAGS = [
    {"name": "health", "description": "Liveness and readiness probes."},
    {"name": "auth", "description": "Sign in, token refresh, sign out and the current user."},
    {"name": "data scope", "description": "Rows visible to the caller under Row Level Security."},
    {
        "name": "analytics",
        "description": "Revenue, orders, customers, delivery and seller analytics.",
    },
    {"name": "reviews", "description": "Review search, topics, sentiment and translation."},
    {"name": "saved views", "description": "Named dashboard filters of the signed-in user."},
    {"name": "account", "description": "Profile and password of the signed-in user."},
    {
        "name": "framework lab",
        "description": "Stored benchmark runs, failure examples and small runs.",
    },
    {
        "name": "copilot",
        "description": "Ask questions in plain language; LangGraph or Google ADK behind one contract.",
    },
    {"name": "meta", "description": "Filter values, metric catalogue and public statistics."},
    {"name": "contact", "description": "Public contact form of the marketing site."},
    {"name": "exports", "description": "Audited CSV exports (permission data:export)."},
    {"name": "admin", "description": "User management and the audit log (administrators only)."},
]

DESCRIPTION = (
    "API of the Marketplace Intelligence Copilot. Authenticated endpoints expect the header "
    "`Authorization: Bearer <access token>`. Errors use RFC 7807 problem details "
    "(`application/problem+json`)."
)


def create_app(settings: Settings | None = None, engines: CopilotEngines | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level, json_output=settings.is_production)
    setup_tracing(settings)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        await startup.enforce(app)
        yield
        await app.state.copilot.engines.aclose()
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
    app.state.db = Database(
        settings.database_url(),
        settings.db_pool_size,
        settings.database_url("app_full") if settings.app_full_password else None,
        statement_timeout_ms=settings.db_statement_timeout_ms,
        pool_timeout=settings.db_pool_timeout_seconds,
        connect_timeout=settings.db_connect_timeout_seconds,
        slow_query_ms=settings.slow_query_ms,
    )
    app.state.throttle = LoginThrottle(
        settings.login_free_attempts,
        settings.login_backoff_base_seconds,
        settings.login_backoff_max_seconds,
    )
    app.state.limiter = limiter
    limiter.enabled = settings.rate_limit_enabled
    configure_login_limit(settings.login_rate_limit)
    configure_public_limit(settings.public_rate_limit)
    configure_contact_limit(settings.contact_rate_limit)
    app.state.metric_engine = MetricEngine(SemanticLayer.load())
    app.state.response_cache = ResponseCache(settings.analytics_cache_max_entries)
    app.state.bench_jobs = JobRegistry()
    app.state.translator = LocalModelTranslator()
    app.state.translate_limiter = UserRateLimiter(settings.translate_rate_per_minute)
    app.state.embedder = EmbeddingService(
        settings.embedding_model,
        settings.embedding_batch_size,
        settings.search_embeddings == "auto",
    )

    app.state.copilot = CopilotState.create(settings, engines)

    install_error_handlers(app)

    v1 = APIRouter(prefix="/api/v1")
    v1.include_router(health.router)
    v1.include_router(auth.router)
    v1.include_router(scope.router)
    v1.include_router(saved_views.router)
    v1.include_router(account.router)
    v1.include_router(lab.router)
    v1.include_router(analytics.router)
    v1.include_router(reviews.router)
    v1.include_router(copilot.router)
    v1.include_router(meta.router)
    v1.include_router(contact.router)
    v1.include_router(exports.router)
    v1.include_router(admin.router)
    app.include_router(v1)
    app.include_router(metrics_router)

    # Added last runs first: security headers, request context, CORS, rate limit, body limit.
    app.add_middleware(BodySizeLimitMiddleware, max_bytes=settings.max_request_bytes)
    app.add_middleware(SlowAPIMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=[
            "Authorization",
            "Content-Type",
            "X-CSRF-Protection",
            "X-Request-ID",
            "traceparent",
        ],
        expose_headers=["X-Request-ID", "X-Trace-ID", "Retry-After"],
        max_age=600,
    )
    app.add_middleware(RequestContextMiddleware)
    app.add_middleware(
        SecurityHeadersMiddleware,
        production=settings.is_production,
        docs_enabled=settings.docs_enabled,
    )
    return app
