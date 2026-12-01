"""Append-only audit trail. IP addresses are stored only as keyed hashes."""

from __future__ import annotations

import json
import uuid
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from ..config import Settings
from ..security.tokens import keyed_hash

LOGIN = "login"
LOGIN_FAILED = "login_failed"
LOGOUT = "logout"
REFRESH_REUSE = "refresh_reuse_detected"
ROLE_CHANGE = "role_change"
USER_CREATE = "user_create"
USER_UPDATE = "user_update"
DATA_EXPORT = "data_export"
COPILOT_RUN = "copilot_run"
ADMIN_ACTION = "admin_action"


async def record(
    session: AsyncSession,
    settings: Settings,
    action: str,
    *,
    actor_id: uuid.UUID | None = None,
    resource: str | None = None,
    detail: dict[str, Any] | None = None,
    ip: str | None = None,
) -> None:
    await session.execute(
        text(
            "INSERT INTO app.audit_log (actor_id, action, resource, detail, ip_hash) "
            "VALUES (:actor, :action, :resource, CAST(:detail AS jsonb), :ip_hash)"
        ),
        {
            "actor": actor_id,
            "action": action,
            "resource": resource,
            "detail": json.dumps(detail or {}),
            "ip_hash": keyed_hash(settings, "ip", ip) if ip else None,
        },
    )
