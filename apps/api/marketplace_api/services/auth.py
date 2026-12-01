"""Authentication workflows: login, refresh token rotation with reuse detection, logout."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from ..config import Settings
from ..errors import ProblemError
from ..security.passwords import hash_password, needs_rehash, verify_password
from ..security.throttle import LoginThrottle
from ..security.tokens import (
    AccessToken,
    create_access_token,
    hash_refresh_token,
    keyed_hash,
    new_refresh_token,
)
from . import audit


@dataclass(frozen=True)
class Session:
    access: AccessToken
    refresh_token: str
    max_age: int


def _invalid_credentials() -> ProblemError:
    return ProblemError(
        401, "invalid-credentials", "Invalid credentials", "The email or password is incorrect."
    )


def _invalid_refresh() -> ProblemError:
    return ProblemError(
        401,
        "invalid-refresh-token",
        "Authentication required",
        "The refresh token is missing, expired or no longer valid.",
    )


async def _insert_refresh_token(
    session: AsyncSession,
    settings: Settings,
    user_id: uuid.UUID,
    family_id: uuid.UUID,
    now: datetime,
) -> tuple[str, uuid.UUID]:
    raw = new_refresh_token()
    token_id = uuid.uuid4()
    await session.execute(
        text(
            "INSERT INTO app.refresh_tokens (token_id, user_id, family_id, token_hash, expires_at) "
            "VALUES (:token_id, :user_id, :family_id, :token_hash, :expires_at)"
        ),
        {
            "token_id": token_id,
            "user_id": user_id,
            "family_id": family_id,
            "token_hash": hash_refresh_token(raw),
            "expires_at": now + timedelta(days=settings.refresh_token_days),
        },
    )
    return raw, token_id


async def login(
    session: AsyncSession,
    settings: Settings,
    throttle: LoginThrottle,
    email: str,
    password: str,
    ip: str,
) -> Session:
    throttle_key = f"{email.lower()}|{ip}"
    wait = throttle.retry_after(throttle_key)
    if wait > 0:
        await audit.record(
            session,
            settings,
            audit.LOGIN_FAILED,
            ip=ip,
            detail={"reason": "backoff", "email_hash": keyed_hash(settings, "email", email)},
        )
        await session.commit()
        raise ProblemError(
            429,
            "login-backoff",
            "Too many failed attempts",
            "Too many failed sign-in attempts. Retry later.",
            {"Retry-After": str(int(wait) + 1)},
        )
    row = (
        (
            await session.execute(
                text(
                    "SELECT user_id, password_hash, role, seller_id, is_active "
                    "FROM app.users WHERE lower(email) = lower(:email)"
                ),
                {"email": email},
            )
        )
        .mappings()
        .first()
    )
    # Always run one verification, against a dummy hash when the account is unknown.
    password_ok = verify_password(row["password_hash"] if row else None, password)
    if row is None or not password_ok or not row["is_active"]:
        throttle.record_failure(throttle_key)
        reason = (
            "unknown_account"
            if row is None
            else ("inactive" if not row["is_active"] else "bad_password")
        )
        await audit.record(
            session,
            settings,
            audit.LOGIN_FAILED,
            actor_id=row["user_id"] if row else None,
            ip=ip,
            detail={"reason": reason, "email_hash": keyed_hash(settings, "email", email)},
        )
        await session.commit()
        raise _invalid_credentials()

    throttle.record_success(throttle_key)
    now = datetime.now(UTC)
    if needs_rehash(row["password_hash"]):
        await session.execute(
            text("UPDATE app.users SET password_hash = :h WHERE user_id = :u"),
            {"h": hash_password(password), "u": row["user_id"]},
        )
    raw, _ = await _insert_refresh_token(session, settings, row["user_id"], uuid.uuid4(), now)
    await audit.record(session, settings, audit.LOGIN, actor_id=row["user_id"], ip=ip)
    await session.commit()
    access = create_access_token(settings, row["user_id"], row["role"], row["seller_id"], now)
    return Session(access, raw, settings.refresh_token_days * 86400)


async def refresh(
    session: AsyncSession, settings: Settings, raw_token: str | None, ip: str
) -> Session:
    if not raw_token:
        raise _invalid_refresh()
    now = datetime.now(UTC)
    row = (
        (
            await session.execute(
                text(
                    "SELECT t.token_id, t.user_id, t.family_id, t.expires_at, t.revoked_at, "
                    "       u.role, u.seller_id, u.is_active "
                    "FROM app.refresh_tokens t JOIN app.users u USING (user_id) "
                    "WHERE t.token_hash = :h FOR UPDATE OF t"
                ),
                {"h": hash_refresh_token(raw_token)},
            )
        )
        .mappings()
        .first()
    )
    if row is None:
        await session.rollback()
        raise _invalid_refresh()
    if row["revoked_at"] is not None:
        # A rotated token was presented again: assume theft and revoke the whole family.
        await session.execute(
            text(
                "UPDATE app.refresh_tokens SET revoked_at = :now "
                "WHERE family_id = :f AND revoked_at IS NULL"
            ),
            {"now": now, "f": row["family_id"]},
        )
        await audit.record(
            session,
            settings,
            audit.REFRESH_REUSE,
            actor_id=row["user_id"],
            ip=ip,
            detail={"family_id": str(row["family_id"])},
        )
        await session.commit()
        raise _invalid_refresh()
    if row["expires_at"] <= now or not row["is_active"]:
        await session.rollback()
        raise _invalid_refresh()

    new_raw, new_id = await _insert_refresh_token(
        session, settings, row["user_id"], row["family_id"], now
    )
    await session.execute(
        text(
            "UPDATE app.refresh_tokens SET revoked_at = :now, replaced_by = :new "
            "WHERE token_id = :id"
        ),
        {"now": now, "new": new_id, "id": row["token_id"]},
    )
    await session.commit()
    access = create_access_token(settings, row["user_id"], row["role"], row["seller_id"], now)
    return Session(access, new_raw, settings.refresh_token_days * 86400)


async def logout(session: AsyncSession, settings: Settings, raw_token: str | None, ip: str) -> None:
    """Revokes the whole token family of the presented token. Idempotent."""
    if not raw_token:
        return
    row = (
        (
            await session.execute(
                text("SELECT user_id, family_id FROM app.refresh_tokens WHERE token_hash = :h"),
                {"h": hash_refresh_token(raw_token)},
            )
        )
        .mappings()
        .first()
    )
    if row is None:
        return
    await session.execute(
        text(
            "UPDATE app.refresh_tokens SET revoked_at = now() "
            "WHERE family_id = :f AND revoked_at IS NULL"
        ),
        {"f": row["family_id"]},
    )
    await audit.record(session, settings, audit.LOGOUT, actor_id=row["user_id"], ip=ip)
    await session.commit()
