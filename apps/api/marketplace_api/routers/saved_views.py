"""Saved dashboard views: a named set of filters for one application page."""

from __future__ import annotations

import json
import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from ..deps import Principal, get_db, require_permission
from ..errors import ProblemError, problem_responses
from ..security.permissions import Permission

router = APIRouter(prefix="/me/saved-views", tags=["saved views"])
READ = Depends(require_permission(Permission.ANALYTICS_READ))
COMMON = problem_responses(401, 403, 422)
MAX_VIEWS_PER_USER = 50
# The filters a dashboard can carry. Anything else is rejected, so the column cannot be used as
# free storage and the client cannot smuggle unexpected keys into a later request.
FILTER_KEYS = {"preset", "from", "to", "state", "category", "seller", "compare"}
MAX_FILTER_VALUES = 50
MAX_VALUE_LENGTH = 80

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]


class SavedViewIn(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "examples": [
                {
                    "name": "Sao Paulo, last quarter",
                    "page": "overview",
                    "filters": {"preset": "quarter", "state": ["SP"], "compare": "previous_period"},
                }
            ]
        },
    )
    name: Name
    page: Literal["overview", "revenue", "customers", "delivery", "sellers", "reviews"]
    filters: dict[str, Any] = Field(default_factory=dict)

    @field_validator("filters")
    @classmethod
    def _check_filters(cls, value: dict[str, Any]) -> dict[str, Any]:
        unknown = set(value) - FILTER_KEYS
        if unknown:
            raise ValueError(f"unknown filter keys: {', '.join(sorted(unknown))}")
        for key, item in value.items():
            values = item if isinstance(item, list) else [item]
            if len(values) > MAX_FILTER_VALUES:
                raise ValueError(f"too many values for {key}")
            for entry in values:
                if not isinstance(entry, str) or len(entry) > MAX_VALUE_LENGTH:
                    raise ValueError(f"invalid value for {key}")
        return value


class SavedView(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "view_id": "0b6f7b0e-6f43-4d6b-a8b5-2d3d6a1f9c11",
                    "name": "Sao Paulo, last quarter",
                    "page": "overview",
                    "filters": {"preset": "quarter", "state": ["SP"]},
                    "created_at": "2018-08-01T10:00:00Z",
                }
            ]
        }
    )
    view_id: uuid.UUID
    name: str
    page: str
    filters: dict[str, Any]
    created_at: datetime


class SavedViewList(BaseModel):
    model_config = ConfigDict(json_schema_extra={"examples": [{"views": []}]})
    views: list[SavedView]


@router.get("", response_model=SavedViewList, summary="List saved views", responses=COMMON)
async def list_views(
    page: str | None = None,
    principal: Principal = READ,
    session: AsyncSession = Depends(get_db),
) -> SavedViewList:
    """The caller's own views, newest first, optionally for one page."""
    rows = (
        (
            await session.execute(
                text(
                    "SELECT view_id, name, page, filters, created_at FROM app.saved_views "
                    "WHERE user_id = :u AND (CAST(:p AS text) IS NULL OR page = :p) "
                    "ORDER BY created_at DESC, view_id"
                ),
                {"u": principal.user_id, "p": page},
            )
        )
        .mappings()
        .all()
    )
    return SavedViewList(views=[SavedView(**r) for r in rows])


@router.post("", response_model=SavedView, status_code=201, summary="Save a view", responses=COMMON)
async def create_view(
    body: SavedViewIn,
    principal: Principal = READ,
    session: AsyncSession = Depends(get_db),
) -> SavedView:
    count = (
        await session.execute(
            text("SELECT count(*) FROM app.saved_views WHERE user_id = :u"),
            {"u": principal.user_id},
        )
    ).scalar_one()
    if count >= MAX_VIEWS_PER_USER:
        raise ProblemError(
            409,
            "saved-view-limit",
            "Too many saved views",
            f"A user can keep up to {MAX_VIEWS_PER_USER} saved views. Delete one first.",
        )
    row = (
        (
            await session.execute(
                text(
                    "INSERT INTO app.saved_views (user_id, name, page, filters) "
                    "VALUES (:u, :n, :p, CAST(:f AS jsonb)) "
                    "RETURNING view_id, name, page, filters, created_at"
                ),
                {
                    "u": principal.user_id,
                    "n": body.name,
                    "p": body.page,
                    "f": json.dumps(body.filters),
                },
            )
        )
        .mappings()
        .one()
    )
    await session.commit()
    return SavedView(**row)


@router.delete(
    "/{view_id}",
    status_code=204,
    summary="Delete a saved view",
    responses=problem_responses(401, 403, 404),
)
async def delete_view(
    view_id: uuid.UUID,
    principal: Principal = READ,
    session: AsyncSession = Depends(get_db),
) -> None:
    """Only the owner can delete a view. Another user's view answers 404, like a missing one."""
    result = await session.execute(
        text("DELETE FROM app.saved_views WHERE view_id = :v AND user_id = :u"),
        {"v": view_id, "u": principal.user_id},
    )
    await session.commit()
    if result.rowcount == 0:  # type: ignore[attr-defined]
        raise ProblemError(404, "saved-view-not-found", "Saved view not found")
