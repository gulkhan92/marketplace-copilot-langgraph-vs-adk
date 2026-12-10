"""Common filter parameters and a builder that applies them to hand-written SQL."""

from __future__ import annotations

import re
from datetime import date
from typing import Annotated, Any

from agent_core.semantic import SemanticLayer
from fastapi import Query
from pydantic import BaseModel, Field

from ..errors import ProblemError
from .periods import Compare

STATE = re.compile(r"^[A-Za-z]{2}$")
MAX_VALUES = 50


class AnalyticsFilters(BaseModel):
    date_from: date | None = None
    date_to: date | None = None
    state: list[str] = Field(default_factory=list)
    category: list[str] = Field(default_factory=list)
    seller_id: list[str] = Field(default_factory=list)
    compare: Compare = "none"

    def semantic_filters(self) -> dict[str, list[str | int]]:
        result: dict[str, list[str | int]] = {}
        for name in ("state", "category", "seller_id"):
            values = getattr(self, name)
            if values:
                result[name] = list(values)
        return result

    def cache_params(self) -> dict[str, Any]:
        return self.model_dump(mode="json")


def get_filters(
    date_from: Annotated[date | None, Query(description="First day (inclusive)")] = None,
    date_to: Annotated[date | None, Query(description="Last day (inclusive)")] = None,
    state: Annotated[
        list[str] | None, Query(max_length=MAX_VALUES, description="Customer state (UF)")
    ] = None,
    category: Annotated[
        list[str] | None, Query(max_length=MAX_VALUES, description="Product category (English)")
    ] = None,
    seller_id: Annotated[list[str] | None, Query(max_length=MAX_VALUES)] = None,
    compare: Annotated[Compare, Query(description="Comparison mode for time series")] = "none",
) -> AnalyticsFilters:
    if date_from and date_to and date_from > date_to:
        raise ProblemError(
            422, "invalid-date-range", "Invalid date range", "date_from must not be after date_to."
        )
    states = [v.upper() for v in state or []]
    if any(not STATE.match(v) for v in states):
        raise ProblemError(422, "invalid-state", "Invalid state", "States are two letter codes.")
    categories = list(category or [])
    sellers = list(seller_id or [])
    if any(len(v) > 80 for v in categories + sellers):
        raise ProblemError(422, "invalid-filter", "Invalid filter", "A filter value is too long.")
    return AnalyticsFilters(
        date_from=date_from,
        date_to=date_to,
        state=states,
        category=categories,
        seller_id=sellers,
        compare=compare,
    )


class FilterBuilder:
    """Builds WHERE clauses for hand-written SQL from the semantic layer definitions.

    A dimension a relation does not expose is applied through the order items of the order
    (a semi-join) when the relation carries order_id. Identifiers come only from the YAML."""

    def __init__(self, layer: SemanticLayer) -> None:
        self.layer = layer

    def where(
        self,
        source: str,
        filters: AnalyticsFilters,
        *,
        date_from: date | None = None,
        date_to: date | None = None,
        date_column: str | None = None,
        prefix: str = "p",
        skip: tuple[str, ...] = (),
    ) -> tuple[list[str], dict[str, Any]]:
        clauses: list[str] = []
        params: dict[str, Any] = {}
        items_relation = self.layer.sources["items"].relation
        for dimension, values in filters.semantic_filters().items():
            if dimension in skip:
                continue
            definition = self.layer.dimensions[dimension]
            key = f"{prefix}_{dimension}"
            params[key] = list(values)
            column = definition.columns.get(source)
            if column:
                clauses.append(f"{column} = ANY(:{key})")
            elif "items" in definition.columns and source in ("orders", "payments"):
                item_column = definition.columns["items"]
                clauses.append(
                    f"order_id IN (SELECT order_id FROM {items_relation} "
                    f"WHERE {item_column} = ANY(:{key}))"
                )
            else:
                raise ProblemError(
                    422,
                    "unsupported-filter",
                    "Unsupported filter",
                    f"The filter '{dimension}' cannot be applied to this endpoint.",
                )
        column_name = date_column or self.layer.sources[source].date_column
        if column_name and date_from:
            params[f"{prefix}_from"] = date_from
            clauses.append(f"{column_name} >= :{prefix}_from")
        if column_name and date_to:
            params[f"{prefix}_to"] = date_to
            clauses.append(f"{column_name} <= :{prefix}_to")
        return clauses, params
