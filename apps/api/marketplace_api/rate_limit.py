"""Per-address rate limiting with slowapi."""

from __future__ import annotations

from slowapi import Limiter
from starlette.requests import Request


def remote_address(request: Request) -> str:
    settings = request.app.state.settings
    if settings.trust_forwarded_for:
        forwarded = request.headers.get("x-forwarded-for", "")
        if forwarded:
            return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


limiter = Limiter(key_func=remote_address, headers_enabled=False)


_login_limit = "10/minute"


def configure_login_limit(value: str) -> None:
    global _login_limit  # noqa: PLW0603
    _login_limit = value


def login_limit() -> str:
    """Resolved on every request so the configured value applies."""
    return _login_limit


_public_limit = "60/minute"


def configure_public_limit(value: str) -> None:
    global _public_limit  # noqa: PLW0603
    _public_limit = value


def public_limit() -> str:
    return _public_limit


_contact_limit = "5/hour"


def configure_contact_limit(value: str) -> None:
    global _contact_limit  # noqa: PLW0603
    _contact_limit = value


def contact_limit() -> str:
    return _contact_limit
