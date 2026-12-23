"""Startup checks. They run once when the API starts and write one log record each.

A database that cannot be reached, or one that is not migrated, stops a production start: a
process that starts anyway would only fail every request. Everywhere else the problem is logged
and the API starts, so the documentation and the health endpoints stay reachable for diagnosis.
The language model server is never required: dashboards work without it."""

from __future__ import annotations

from dataclasses import dataclass

import structlog
from fastapi import FastAPI
from sqlalchemy import text

log = structlog.get_logger("startup")


class StartupError(RuntimeError):
    """A check that a production start requires has failed."""


@dataclass(frozen=True)
class Check:
    name: str
    ok: bool
    detail: str = ""
    required: bool = True


async def run_checks(app: FastAPI) -> list[Check]:
    settings = app.state.settings
    checks: list[Check] = []
    try:
        async with app.state.db.sessionmaker() as session:
            await session.execute(text("SELECT 1"))
            roles = (await session.execute(text("SELECT count(*) FROM app.roles"))).scalar_one()
        checks.append(Check("database", True, "reachable"))
        checks.append(
            Check(
                "schema",
                roles > 0,
                "migrated" if roles else "no roles found, run the migrations (make db-migrate)",
            )
        )
    except Exception as exc:  # noqa: BLE001
        checks.append(Check("database", False, f"not reachable ({type(exc).__name__})"))
    checks.append(
        Check(
            "app_full_role",
            bool(settings.app_full_password),
            "configured" if settings.app_full_password else "not set, wide scans use app_user",
            required=False,
        )
    )
    llm = await app.state.copilot.engines.health(
        settings.llm_probe_timeout_seconds, settings.llm_probe_ttl_seconds
    )
    checks.append(
        Check(
            "llm_server",
            llm.status != "down",
            llm.status if llm.status != "down" else (llm.detail or "down"),
            required=False,
        )
    )
    for check in checks:
        emit = log.info if check.ok else (log.error if check.required else log.warning)
        emit("startup_check", check=check.name, ok=check.ok, detail=check.detail)
    return checks


async def enforce(app: FastAPI) -> list[Check]:
    checks = await run_checks(app)
    failed = [c for c in checks if c.required and not c.ok]
    if failed and app.state.settings.is_production:
        names = ", ".join(c.name for c in failed)
        raise StartupError(f"Startup checks failed: {names}. See the log for details.")
    return checks
