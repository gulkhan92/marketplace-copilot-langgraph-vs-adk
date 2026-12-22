"""The signed-in user's own account: profile and password."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from ..config import Settings
from ..deps import Principal, client_ip, current_principal, get_db, get_settings_dep
from ..errors import ProblemError, problem_responses
from ..schemas import UserProfile
from ..security.passwords import (
    MAX_PASSWORD_LENGTH,
    MIN_PASSWORD_LENGTH,
    hash_password,
    verify_password,
)
from ..security.tokens import hash_refresh_token
from ..services import audit

router = APIRouter(tags=["account"])
COMMON = problem_responses(401, 422)

DisplayName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]


class ProfileUpdate(BaseModel):
    model_config = ConfigDict(
        extra="forbid", json_schema_extra={"examples": [{"display_name": "Ada Example"}]}
    )
    display_name: DisplayName


class PasswordChange(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "examples": [
                {"current_password": "the-old-demo-password", "new_password": "a-new-long-password"}
            ]
        },
    )
    current_password: Annotated[
        str, StringConstraints(min_length=1, max_length=MAX_PASSWORD_LENGTH)
    ]
    new_password: Annotated[
        str, StringConstraints(min_length=MIN_PASSWORD_LENGTH, max_length=MAX_PASSWORD_LENGTH)
    ]


class PasswordChanged(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={"examples": [{"status": "changed", "other_sessions_closed": 1}]}
    )
    status: str = "changed"
    other_sessions_closed: int = Field(
        description="Refresh token families revoked on other devices"
    )


@router.patch(
    "/me/profile",
    response_model=UserProfile,
    summary="Change the display name",
    responses=COMMON,
)
async def update_profile(
    body: ProfileUpdate,
    principal: Principal = Depends(current_principal),
    session: AsyncSession = Depends(get_db),
) -> UserProfile:
    """Only the display name can be changed here. Role, seller scope and status belong to an
    administrator."""
    await session.execute(
        text("UPDATE app.users SET display_name = :n WHERE user_id = :u"),
        {"n": body.display_name, "u": principal.user_id},
    )
    await session.commit()
    return UserProfile(
        user_id=principal.user_id,
        email=principal.email,
        display_name=body.display_name,
        role=principal.role,
        seller_id=principal.seller_id,
        permissions=sorted(p.value for p in principal.permissions),
    )


@router.post(
    "/auth/password",
    response_model=PasswordChanged,
    summary="Change the password",
    responses=problem_responses(401, 403, 422, 429),
)
async def change_password(
    body: PasswordChange,
    request: Request,
    principal: Principal = Depends(current_principal),
    session: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings_dep),
) -> PasswordChanged:
    """Lives under /auth because the refresh cookie is scoped to that path: the server can then tell
    which session made the change. Needs the current password. Sessions on other devices are closed; the session that made the
    change stays signed in. A wrong current password answers 403 and is audited."""
    stored = (
        await session.execute(
            text("SELECT password_hash FROM app.users WHERE user_id = :u"), {"u": principal.user_id}
        )
    ).scalar_one_or_none()
    ip = client_ip(request)
    if not verify_password(stored, body.current_password):
        await audit.record(
            session,
            settings,
            audit.PASSWORD_CHANGE_FAILED,
            actor_id=principal.user_id,
            resource=f"user:{principal.user_id}",
            ip=ip,
        )
        await session.commit()
        raise ProblemError(
            403, "wrong-password", "Wrong password", "The current password is not correct."
        )
    if body.new_password == body.current_password:
        raise ProblemError(
            422, "password-unchanged", "Choose another password", "The new password is the same."
        )
    await session.execute(
        text("UPDATE app.users SET password_hash = :h WHERE user_id = :u"),
        {"h": hash_password(body.new_password), "u": principal.user_id},
    )
    cookie = request.cookies.get(settings.refresh_cookie_name)
    current_family = None
    if cookie:
        current_family = (
            await session.execute(
                text("SELECT family_id FROM app.refresh_tokens WHERE token_hash = :h"),
                {"h": hash_refresh_token(cookie)},
            )
        ).scalar_one_or_none()
    closed = (
        await session.execute(
            text(
                "SELECT count(DISTINCT family_id) FROM app.refresh_tokens WHERE user_id = :u "
                "AND revoked_at IS NULL AND (CAST(:f AS uuid) IS NULL OR family_id <> :f)"
            ),
            {"u": principal.user_id, "f": current_family},
        )
    ).scalar_one()
    await session.execute(
        text(
            "UPDATE app.refresh_tokens SET revoked_at = now() WHERE user_id = :u "
            "AND revoked_at IS NULL AND (CAST(:f AS uuid) IS NULL OR family_id <> :f)"
        ),
        {"u": principal.user_id, "f": current_family},
    )
    await audit.record(
        session,
        settings,
        audit.PASSWORD_CHANGE,
        actor_id=principal.user_id,
        resource=f"user:{principal.user_id}",
        ip=ip,
    )
    await session.commit()
    return PasswordChanged(other_sessions_closed=int(closed))
