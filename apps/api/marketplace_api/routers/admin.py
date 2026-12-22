from __future__ import annotations

import csv
import io
import json
import os
import time
import uuid
from datetime import date, datetime
from typing import Any

import httpx
from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import BaseModel, ConfigDict
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from .. import __version__
from ..analytics.reviews import CANDIDATES, RRF_K, EmbeddingService
from ..config import Settings
from ..db import Database
from ..deps import (
    Principal,
    client_ip,
    get_database,
    get_scoped_db,
    get_settings_dep,
    require_permission,
)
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


AUDIT_COLUMNS = ["audit_id", "ts", "actor_id", "actor_email", "action", "resource", "detail"]


def _audit_query(
    limit: int,
    before_id: int | None,
    action: list[str] | None,
    actor_id: uuid.UUID | None,
    date_from: date | None,
    date_to: date | None,
) -> tuple[str, dict[str, Any]]:
    sql = (
        "SELECT a.audit_id, a.ts, a.actor_id, u.email AS actor_email, a.action, a.resource, a.detail "
        "FROM app.audit_log a LEFT JOIN app.users u ON u.user_id = a.actor_id "
        "WHERE (CAST(:before AS bigint) IS NULL OR a.audit_id < :before) "
        "AND (CAST(:actions AS text[]) IS NULL OR a.action = ANY(CAST(:actions AS text[]))) "
        "AND (CAST(:actor AS uuid) IS NULL OR a.actor_id = :actor) "
        "AND (CAST(:dfrom AS date) IS NULL OR a.ts >= CAST(:dfrom AS date)) "
        "AND (CAST(:dto AS date) IS NULL OR a.ts < CAST(:dto AS date) + 1) "
        "ORDER BY a.audit_id DESC LIMIT :limit"
    )
    return sql, {
        "before": before_id,
        "actions": action or None,
        "actor": actor_id,
        "dfrom": date_from,
        "dto": date_to,
        "limit": limit,
    }


@router.get(
    "/audit-log",
    response_model=list[AuditEntry],
    summary="Read the audit log",
    responses=problem_responses(401, 403),
)
async def read_audit_log(
    limit: int = Query(50, ge=1, le=500),
    before_id: int | None = Query(None, ge=1, description="Return entries older than this id"),
    action: list[str] | None = Query(None, max_length=20, description="One or more actions"),
    actor_id: uuid.UUID | None = Query(None),
    date_from: date | None = Query(None),
    date_to: date | None = Query(None),
    _: Principal = READ_AUDIT,
    session: AsyncSession = Depends(get_scoped_db),
) -> list[AuditEntry]:
    """Newest first. Filter by action, actor and day; page with `before_id`."""
    sql, params = _audit_query(limit, before_id, action, actor_id, date_from, date_to)
    rows = (await session.execute(text(sql), params)).mappings().all()
    return [AuditEntry(**r) for r in rows]


def _cell(value: Any) -> str:
    text_value = json.dumps(value, default=str) if isinstance(value, dict) else str(value or "")
    return (
        "'" + text_value if text_value.startswith(("=", "+", "-", "@", "\t", "\r")) else text_value
    )


@router.get(
    "/audit-log.csv",
    summary="Export the audit log as CSV",
    response_class=Response,
    responses={
        200: {
            "description": "CSV file",
            "content": {
                "text/csv": {
                    "example": "audit_id,ts,actor_id,actor_email,action,resource,detail\n"
                    "7,2026-12-14T10:00:00+00:00,,admin@example.com,login,,{}\n"
                }
            },
        },
        **problem_responses(401, 403),
    },
)
async def export_audit_log(
    request: Request,
    limit: int = Query(1000, ge=1, le=5000),
    action: list[str] | None = Query(None, max_length=20),
    actor_id: uuid.UUID | None = Query(None),
    date_from: date | None = Query(None),
    date_to: date | None = Query(None),
    principal: Principal = READ_AUDIT,
    session: AsyncSession = Depends(get_scoped_db),
    settings: Settings = Depends(get_settings_dep),
) -> Response:
    """Same filters as the viewer. The export itself is recorded in the audit log."""
    sql, params = _audit_query(limit, None, action, actor_id, date_from, date_to)
    rows = (await session.execute(text(sql), params)).mappings().all()
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(AUDIT_COLUMNS)
    for r in rows:
        writer.writerow([_cell(r[c]) for c in AUDIT_COLUMNS])
    await audit.record(
        session,
        settings,
        audit.DATA_EXPORT,
        actor_id=principal.user_id,
        resource="export:audit-log",
        detail={"rows": len(rows)},
        ip=client_ip(request),
    )
    return Response(
        buffer.getvalue().encode("utf-8"),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="audit-log-{date.today().isoformat()}.csv"',
            "Cache-Control": "no-store",
        },
    )


class Component(BaseModel):
    name: str
    status: str
    detail: str
    latency_ms: float | None = None


class SystemStatus(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "version": "0.3.0",
                    "environment": "development",
                    "checked_at": "2026-12-14T10:00:00+00:00",
                    "components": [
                        {
                            "name": "Database",
                            "status": "ok",
                            "detail": "Reachable and migrated.",
                            "latency_ms": 2.1,
                        }
                    ],
                    "model_settings": {
                        "model": "local-model",
                        "thinking": False,
                        "editable": False,
                    },
                }
            ]
        }
    )
    version: str
    environment: str
    checked_at: datetime
    components: list[Component]
    model_settings: dict[str, Any]


async def _probe_llm(base_url: str) -> Component:
    started = time.perf_counter()
    try:
        async with httpx.AsyncClient(timeout=2.0) as client:
            response = await client.get(f"{base_url.rstrip('/')}/models")
        ms = (time.perf_counter() - started) * 1000
        if response.status_code < 400:
            return Component(
                name="Language model server",
                status="ok",
                detail="Reachable.",
                latency_ms=round(ms, 1),
            )
        return Component(
            name="Language model server",
            status="degraded",
            detail=f"Answered HTTP {response.status_code}.",
            latency_ms=round(ms, 1),
        )
    except httpx.HTTPError:
        return Component(
            name="Language model server",
            status="down",
            detail="Not reachable. Dashboards work; the copilot is unavailable.",
        )


@router.get(
    "/system",
    response_model=SystemStatus,
    summary="System health and model settings",
    responses=problem_responses(401, 403),
)
async def system_status(
    request: Request,
    _: Principal = READ_AUDIT,
    db: Database = Depends(get_database),
    settings: Settings = Depends(get_settings_dep),
) -> SystemStatus:
    """Health of the database, the language model server and the embedding model, and the settings
    the agents run with. The settings come from the environment and are read-only here: changing
    them needs a restart, so no endpoint writes them."""
    from agent_core.config import AgentSettings

    agent = AgentSettings()
    components: list[Component] = []
    started = time.perf_counter()
    try:
        async with db.sessionmaker() as session:
            await session.execute(text("SELECT 1"))
            roles = (await session.execute(text("SELECT count(*) FROM app.roles"))).scalar_one()
        ms = round((time.perf_counter() - started) * 1000, 1)
        components.append(
            Component(
                name="Database",
                status="ok" if roles else "degraded",
                detail="Reachable and migrated." if roles else "Reachable, schema not migrated.",
                latency_ms=ms,
            )
        )
    except Exception:  # noqa: BLE001
        components.append(Component(name="Database", status="down", detail="Not reachable."))
    components.append(await _probe_llm(agent.llm_base_url))
    embedder: EmbeddingService = request.app.state.embedder
    components.append(
        Component(
            name="Embedding model",
            status="ok" if embedder.available else "degraded",
            detail=(
                f"{embedder.model_name} is available or loads on first use."
                if embedder.available
                else "Semantic search is off or cooling down after a failed load; keyword search still works."
            ),
        )
    )
    return SystemStatus(
        version=__version__,
        environment=settings.app_env,
        checked_at=datetime.now().astimezone(),
        components=components,
        model_settings={
            "model": agent.llm_model,
            "server": agent.llm_base_url,
            "thinking": agent.llm_thinking,
            "tool_call_parser": os.environ.get("LLM_TOOL_PARSER", "qwen3_coder"),
            "temperature_note": "Set per run: 0 for answers, 0.3 in the low temperature benchmark cells.",
            "timeout_seconds": agent.llm_timeout_seconds,
            "max_retries": agent.llm_max_retries,
            "seed": agent.llm_seed,
            "embedding_model": embedder.model_name,
            "retrieval": {
                "method": "hybrid pgvector and full text with reciprocal rank fusion",
                "rrf_k": RRF_K,
                "candidates": CANDIDATES,
            },
            "agent_limits": {
                "statement_timeout_ms": agent.statement_timeout_ms,
                "max_result_rows": agent.max_result_rows,
            },
            "copilot": {
                "max_concurrent": settings.copilot_max_concurrent,
                "queue_size": settings.copilot_queue_size,
                "run_timeout_seconds": settings.copilot_run_timeout_seconds,
                "rate_per_minute": settings.copilot_rate_per_minute,
            },
            "editable": False,
        },
    )
