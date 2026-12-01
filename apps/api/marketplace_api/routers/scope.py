from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from ..deps import Principal, get_scoped_db, require_permission
from ..errors import problem_responses
from ..schemas import DataScope
from ..security.permissions import Permission

router = APIRouter(prefix="/me", tags=["data scope"])

READ_ANALYTICS = Depends(require_permission(Permission.ANALYTICS_READ))


@router.get(
    "/data-scope",
    response_model=DataScope,
    summary="Rows visible to the caller",
    responses=problem_responses(401, 403),
)
async def data_scope(
    principal: Principal = READ_ANALYTICS,
    session: AsyncSession = Depends(get_scoped_db),
) -> DataScope:
    """Counts the rows the caller can read. A seller sees only the rows of the own seller
    account because the counts are computed under Row Level Security."""
    row = (
        (
            await session.execute(
                text(
                    "SELECT (SELECT count(*) FROM core.fact_order_items) AS order_items, "
                    "(SELECT count(*) FROM core.fact_orders) AS orders, "
                    "(SELECT count(*) FROM core.dim_seller) AS sellers, "
                    "(SELECT count(*) FROM rag.review_chunks) AS review_chunks"
                )
            )
        )
        .mappings()
        .one()
    )
    return DataScope(role=principal.role, seller_id=principal.seller_id, **row)
