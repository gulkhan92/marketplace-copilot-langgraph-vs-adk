"""Request dependencies: settings, database, authentication, authorization, CSRF."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass

import jwt
from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from .config import Settings
from .db import Database
from .errors import ProblemError
from .security.permissions import Permission, Role, permissions_for
from .security.throttle import LoginThrottle
from .security.tokens import decode_access_token

bearer_scheme = HTTPBearer(auto_error=False, description="Short-lived access token")

CSRF_HEADER = "X-CSRF-Protection"
CSRF_VALUE = "1"


@dataclass(frozen=True)
class Principal:
    user_id: uuid.UUID
    email: str
    display_name: str
    role: str
    seller_id: str | None

    @property
    def scope_key(self) -> str:
        """Cache scope. Roles that see every row share one key, a seller gets its own."""
        if self.role == Role.SELLER.value:
            return f"seller:{self.seller_id}"
        return "all"

    @property
    def permissions(self) -> frozenset[Permission]:
        return permissions_for(self.role)


def get_settings_dep(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


def get_database(request: Request) -> Database:
    db: Database = request.app.state.db
    return db


def get_throttle(request: Request) -> LoginThrottle:
    throttle: LoginThrottle = request.app.state.throttle
    return throttle


def client_ip(request: Request) -> str:
    settings: Settings = request.app.state.settings
    if settings.trust_forwarded_for:
        forwarded = request.headers.get("x-forwarded-for", "")
        if forwarded:
            return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


async def get_db(db: Database = Depends(get_database)) -> AsyncIterator[AsyncSession]:
    """Plain session for unscoped tables (accounts, tokens, audit). Callers commit explicitly."""
    async with db.sessionmaker() as session:
        yield session


def _unauthorized(detail: str) -> ProblemError:
    return ProblemError(
        401, "unauthorized", "Authentication required", detail, {"WWW-Authenticate": "Bearer"}
    )


async def current_principal(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    settings: Settings = Depends(get_settings_dep),
    db: Database = Depends(get_database),
) -> Principal:
    if credentials is None:
        raise _unauthorized("A bearer access token is required.")
    try:
        claims = decode_access_token(settings, credentials.credentials)
        user_id = uuid.UUID(str(claims["sub"]))
    except (jwt.PyJWTError, ValueError, KeyError) as exc:
        raise _unauthorized("The access token is invalid or expired.") from exc
    # Role and status come from the database on every request, so a role change or a
    # deactivation takes effect immediately instead of when the token expires.
    async with db.sessionmaker() as session:
        row = (
            (
                await session.execute(
                    text(
                        "SELECT user_id, email, display_name, role, seller_id, is_active "
                        "FROM app.users WHERE user_id = :uid"
                    ),
                    {"uid": user_id},
                )
            )
            .mappings()
            .first()
        )
    if row is None or not row["is_active"]:
        raise _unauthorized("The account is not available.")
    return Principal(
        row["user_id"], row["email"], row["display_name"], row["role"], row["seller_id"]
    )


def require_permission(permission: Permission) -> Callable[..., Principal]:
    async def dependency(principal: Principal = Depends(current_principal)) -> Principal:
        if permission not in principal.permissions:
            raise ProblemError(
                403,
                "forbidden",
                "Permission denied",
                f"The role '{principal.role}' does not have the permission '{permission.value}'.",
            )
        return principal

    return dependency


def require_role(*roles: Role) -> Callable[..., Principal]:
    allowed = {r.value for r in roles}

    async def dependency(principal: Principal = Depends(current_principal)) -> Principal:
        if principal.role not in allowed:
            raise ProblemError(
                403,
                "forbidden",
                "Permission denied",
                f"The role '{principal.role}' cannot use this endpoint.",
            )
        return principal

    return dependency


async def get_scoped_db(
    principal: Principal = Depends(current_principal),
    db: Database = Depends(get_database),
) -> AsyncIterator[AsyncSession]:
    """Session whose transaction carries the caller scope, so Row Level Security applies."""
    async with db.scoped(principal.role, principal.seller_id) as session:
        yield session


async def require_csrf_header(
    request: Request, settings: Settings = Depends(get_settings_dep)
) -> None:
    """Cookie-authenticated endpoints need a custom header that a cross-site form cannot set,
    and, when the browser sends an Origin header, an origin from the allowlist."""
    if request.headers.get(CSRF_HEADER) != CSRF_VALUE:
        raise ProblemError(
            403,
            "csrf-header-missing",
            "CSRF protection",
            f"The {CSRF_HEADER} header with the value {CSRF_VALUE} is required.",
        )
    origin = request.headers.get("origin")
    if origin and origin not in settings.cors_origins:
        raise ProblemError(
            403, "origin-not-allowed", "CSRF protection", "The request origin is not allowed."
        )
