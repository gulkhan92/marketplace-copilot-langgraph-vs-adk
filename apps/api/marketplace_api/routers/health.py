from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from sqlalchemy import text

from .. import __version__
from ..db import Database
from ..deps import get_database
from ..errors import problem_response, problem_responses
from ..schemas import HealthStatus

router = APIRouter(prefix="/health", tags=["health"])


@router.get("/live", response_model=HealthStatus, summary="Liveness probe")
async def live() -> HealthStatus:
    """Returns 200 while the process is running. Does not touch dependencies."""
    return HealthStatus(status="ok", version=__version__)


@router.get(
    "/ready",
    response_model=HealthStatus,
    summary="Readiness probe",
    responses=problem_responses(503),
)
async def ready(request: Request, db: Database = Depends(get_database)):  # noqa: ANN201
    """Returns 200 when the database accepts connections and the schema is migrated."""
    try:
        async with db.sessionmaker() as session:
            await session.execute(text("SELECT 1"))
            roles = (await session.execute(text("SELECT count(*) FROM app.roles"))).scalar_one()
    except Exception:  # noqa: BLE001
        return problem_response(
            request, 503, "not-ready", "Service not ready", "The database is not reachable."
        )
    if roles == 0:
        return problem_response(
            request, 503, "not-ready", "Service not ready", "The database schema is not migrated."
        )
    return HealthStatus(
        status="ok", version=__version__, checks={"database": "ok", "schema": "migrated"}
    )
