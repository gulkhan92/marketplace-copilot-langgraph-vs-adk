from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from ..config import Settings
from ..deps import Principal, get_scoped_db, get_settings_dep, require_permission
from ..errors import ProblemError, problem_responses
from ..schemas import AdminUser, AuditEntry, UserCreate, UserUpdate
from ..security.passwords import hash_password
from ..security.permissions import Permission, Role
from ..services import audit

router = APIRouter(prefix="/admin", tags=["admin"])

MANAGE_USERS = Depends(require_permission(Permission.USERS_MANAGE))
READ_AUDIT = Depends(require_permission(Permission.AUDIT_READ))

USER_COLUMNS = "user_id, email, display_name, role, seller_id, is_active, created_at"
VALID_ROLES = {r.value for r in Role}


def _check_role_scope(role: str, seller_id: str | None) -> None:
    if role not in VALID_ROLES:
        raise ProblemError(
            422, "invalid-role", "Invalid role", f"Role must be one of {sorted(VALID_ROLES)}."
        )
    if (role == Role.SELLER.value) != (seller_id is not None):
        raise ProblemError(
            422,
            "invalid-seller-scope",
            "Invalid seller scope",
            "A seller_id is required for the seller role and not allowed for other roles.",
        )


@router.get(
    "/users",
    response_model=list[AdminUser],
    summary="List users",
    responses=problem_responses(401, 403),
)
async def list_users(
    _: Principal = MANAGE_USERS,
    session: AsyncSession = Depends(get_scoped_db),
) -> list[AdminUser]:
    rows = (
        (
            await session.execute(
                text(f"SELECT {USER_COLUMNS} FROM app.users ORDER BY created_at, email")
            )
        )
        .mappings()
        .all()
    )
    return [AdminUser(**r) for r in rows]


@router.post(
    "/users",
    response_model=AdminUser,
    status_code=201,
    summary="Create a user",
    responses=problem_responses(401, 403, 409, 422),
)
async def create_user(
    body: UserCreate,
    principal: Principal = MANAGE_USERS,
    session: AsyncSession = Depends(get_scoped_db),
    settings: Settings = Depends(get_settings_dep),
) -> AdminUser:
    _check_role_scope(body.role, body.seller_id)
    try:
        async with session.begin_nested():
            row = (
                (
                    await session.execute(
                        text(
                            "INSERT INTO app.users (email, display_name, password_hash, role, seller_id) "
                            f"VALUES (lower(:email), :name, :hash, :role, :seller) RETURNING {USER_COLUMNS}"
                        ),
                        {
                            "email": body.email,
                            "name": body.display_name,
                            "hash": hash_password(body.password),
                            "role": body.role,
                            "seller": body.seller_id,
                        },
                    )
                )
                .mappings()
                .one()
            )
    except IntegrityError as exc:
        raise ProblemError(
            409,
            "user-conflict",
            "User cannot be created",
            "The email is already registered or the seller does not exist.",
        ) from exc
    await audit.record(
        session,
        settings,
        audit.USER_CREATE,
        actor_id=principal.user_id,
        resource=f"user:{row['user_id']}",
        detail={"role": body.role},
    )
    return AdminUser(**row)


@router.patch(
    "/users/{user_id}",
    response_model=AdminUser,
    summary="Change role, scope or status",
    responses=problem_responses(401, 403, 404, 409, 422),
)
async def update_user(
    user_id: uuid.UUID,
    body: UserUpdate,
    principal: Principal = MANAGE_USERS,
    session: AsyncSession = Depends(get_scoped_db),
    settings: Settings = Depends(get_settings_dep),
) -> AdminUser:
    current = (
        (
            await session.execute(
                text(f"SELECT {USER_COLUMNS} FROM app.users WHERE user_id = :id FOR UPDATE"),
                {"id": user_id},
            )
        )
        .mappings()
        .first()
    )
    if current is None:
        raise ProblemError(404, "user-not-found", "User not found", None)
    if user_id == principal.user_id and (body.role or body.is_active is False):
        raise ProblemError(
            409,
            "self-modification",
            "Action not allowed",
            "Administrators cannot change their own role or deactivate themselves.",
        )
    role = body.role or current["role"]
    seller_id = (
        body.seller_id if (body.role or body.seller_id is not None) else current["seller_id"]
    )
    if body.role and body.role != Role.SELLER.value and body.seller_id is None:
        seller_id = None
    _check_role_scope(role, seller_id)
    is_active = current["is_active"] if body.is_active is None else body.is_active
    name = body.display_name or current["display_name"]
    try:
        async with session.begin_nested():
            row = (
                (
                    await session.execute(
                        text(
                            "UPDATE app.users SET role = :role, seller_id = :seller, is_active = :active, "
                            f"display_name = :name WHERE user_id = :id RETURNING {USER_COLUMNS}"
                        ),
                        {
                            "role": role,
                            "seller": seller_id,
                            "active": is_active,
                            "name": name,
                            "id": user_id,
                        },
                    )
                )
                .mappings()
                .one()
            )
    except IntegrityError as exc:
        raise ProblemError(
            409, "user-conflict", "User cannot be updated", "The seller does not exist."
        ) from exc
    if not is_active:
        await session.execute(
            text(
                "UPDATE app.refresh_tokens SET revoked_at = now() WHERE user_id = :id AND revoked_at IS NULL"
            ),
            {"id": user_id},
        )
    if role != current["role"]:
        await audit.record(
            session,
            settings,
            audit.ROLE_CHANGE,
            actor_id=principal.user_id,
            resource=f"user:{user_id}",
            detail={"from": current["role"], "to": role},
        )
    if (
        is_active != current["is_active"]
        or name != current["display_name"]
        or seller_id != current["seller_id"]
    ):
        await audit.record(
            session,
            settings,
            audit.USER_UPDATE,
            actor_id=principal.user_id,
            resource=f"user:{user_id}",
            detail={"is_active": is_active},
        )
    return AdminUser(**row)


@router.get(
    "/audit-log",
    response_model=list[AuditEntry],
    summary="Read the audit log",
    responses=problem_responses(401, 403),
)
async def read_audit_log(
    limit: int = Query(50, ge=1, le=500),
    before_id: int | None = Query(None, ge=1, description="Return entries older than this id"),
    action: str | None = Query(None, max_length=64),
    _: Principal = READ_AUDIT,
    session: AsyncSession = Depends(get_scoped_db),
) -> list[AuditEntry]:
    rows = (
        (
            await session.execute(
                text(
                    "SELECT audit_id, ts, actor_id, action, resource, detail FROM app.audit_log "
                    "WHERE (CAST(:before AS bigint) IS NULL OR audit_id < :before) "
                    "AND (CAST(:action AS text) IS NULL OR action = :action) "
                    "ORDER BY audit_id DESC LIMIT :limit"
                ),
                {"before": before_id, "action": action, "limit": limit},
            )
        )
        .mappings()
        .all()
    )
    return [AuditEntry(**r) for r in rows]
