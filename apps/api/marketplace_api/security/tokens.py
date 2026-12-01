"""Access tokens (JWT) and opaque refresh tokens."""

from __future__ import annotations

import hashlib
import hmac
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import jwt

from ..config import Settings

ALGORITHM = "HS256"


@dataclass(frozen=True)
class AccessToken:
    token: str
    expires_in: int


def create_access_token(
    settings: Settings,
    user_id: uuid.UUID,
    role: str,
    seller_id: str | None,
    now: datetime | None = None,
) -> AccessToken:
    issued = now or datetime.now(UTC)
    expires = issued + timedelta(minutes=settings.access_token_minutes)
    claims: dict[str, object] = {
        "sub": str(user_id),
        "role": role,
        "iss": settings.jwt_issuer,
        "aud": settings.jwt_audience,
        "iat": int(issued.timestamp()),
        "nbf": int(issued.timestamp()),
        "exp": int(expires.timestamp()),
        "jti": uuid.uuid4().hex,
        "typ": "access",
    }
    if seller_id:
        claims["seller_id"] = seller_id
    token = jwt.encode(claims, settings.jwt_secret, algorithm=ALGORITHM)
    return AccessToken(token, settings.access_token_minutes * 60)


def decode_access_token(settings: Settings, token: str) -> dict[str, object]:
    """Raises jwt.PyJWTError for any invalid, expired or mismatched token."""
    claims = jwt.decode(
        token,
        settings.jwt_secret,
        algorithms=[ALGORITHM],
        audience=settings.jwt_audience,
        issuer=settings.jwt_issuer,
        options={"require": ["exp", "iat", "sub", "iss", "aud", "jti"]},
    )
    if claims.get("typ") != "access":
        raise jwt.InvalidTokenError("wrong token type")
    return claims


def new_refresh_token() -> str:
    return secrets.token_urlsafe(48)


def hash_refresh_token(raw: str) -> str:
    """Refresh tokens are 384 random bits, so a plain SHA-256 digest is sufficient."""
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def keyed_hash(settings: Settings, purpose: str, value: str) -> str:
    """HMAC used for the audit trail so raw IP addresses and emails are never stored."""
    key = f"{settings.audit_hash_key}:{purpose}".encode()
    return hmac.new(key, value.lower().encode("utf-8"), hashlib.sha256).hexdigest()
