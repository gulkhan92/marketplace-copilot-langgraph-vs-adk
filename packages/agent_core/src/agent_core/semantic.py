"""Semantic layer: loads metrics.yaml and dimensions.yaml, validates them and compiles
a MetricQuerySpec into parameterized SQL.

Only identifiers and expressions taken from the two YAML files are interpolated into SQL.
All user supplied values are passed as bound parameters.
"""

from __future__ import annotations

import re
from datetime import date
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, Field, model_validator

DEFAULT_SEMANTIC_DIR = Path(__file__).resolve().parents[4] / "data" / "semantic"
IDENTIFIER = re.compile(r"^[a-z_][a-z0-9_]*(\.[a-z_][a-z0-9_]*)?$")
MAX_LIMIT = 10_000

Grain = Literal["day", "week", "month", "quarter", "year"]


class Source(BaseModel):
    relation: str
    date_column: str | None
    description: str


class Dimension(BaseModel):
    name: str
    label: str
    columns: dict[str, str]


class Metric(BaseModel):
    name: str
    label: str
    format: str
    grain: str
    description: str
    tooltip: str
    assumption: bool = False
    expressions: dict[str, str]


class Parameter(BaseModel):
    default: float
    description: str


class MetricQuerySpec(BaseModel):
    """A structured, validated request for aggregated metrics."""

    metrics: list[str] = Field(min_length=1)
    dimensions: list[str] = []
    filters: dict[str, list[str | int]] = {}
    date_from: date | None = None
    date_to: date | None = None
    grain: Grain | None = None
    parameters: dict[str, float] = {}
    order_by: str | None = None
    descending: bool = False
    limit: int = Field(default=1000, ge=1, le=MAX_LIMIT)

    @model_validator(mode="after")
    def _check_dates(self) -> MetricQuerySpec:
        if self.date_from and self.date_to and self.date_from > self.date_to:
            raise ValueError("date_from must not be after date_to")
        return self


class SemanticError(ValueError):
    """Raised for invalid definitions or specs."""


class SemanticLayer(BaseModel):
    sources: dict[str, Source]
    time_grains: list[str]
    dimensions: dict[str, Dimension]
    metrics: dict[str, Metric]
    parameters: dict[str, Parameter]

    @classmethod
    def load(cls, directory: Path | None = None) -> SemanticLayer:
        directory = directory or DEFAULT_SEMANTIC_DIR
        metrics_doc = yaml.safe_load((directory / "metrics.yaml").read_text(encoding="utf-8"))
        dims_doc = yaml.safe_load((directory / "dimensions.yaml").read_text(encoding="utf-8"))
        layer = cls(
            sources={k: Source(**v) for k, v in dims_doc["sources"].items()},
            time_grains=dims_doc["time_grains"],
            dimensions={d["name"]: Dimension(**d) for d in dims_doc["dimensions"]},
            metrics={m["name"]: Metric(**m) for m in metrics_doc["metrics"]},
            parameters={k: Parameter(**v) for k, v in metrics_doc.get("parameters", {}).items()},
        )
        layer.validate_definitions()
        return layer

    def validate_definitions(self) -> None:
        for name, source in self.sources.items():
            for ident in (source.relation, source.date_column):
                if ident and not IDENTIFIER.match(ident):
                    raise SemanticError(f"source {name}: invalid identifier {ident!r}")
        for dim in self.dimensions.values():
            for source, column in dim.columns.items():
                if source not in self.sources:
                    raise SemanticError(f"dimension {dim.name}: unknown source {source}")
                if not IDENTIFIER.match(column):
                    raise SemanticError(f"dimension {dim.name}: invalid column {column!r}")
        seen: set[str] = set()
        for metric in self.metrics.values():
            if metric.name in seen:
                raise SemanticError(f"duplicate metric {metric.name}")
            seen.add(metric.name)
            if not metric.expressions:
                raise SemanticError(f"metric {metric.name} has no expressions")
            for source, expression in metric.expressions.items():
                if source not in self.sources:
                    raise SemanticError(f"metric {metric.name}: unknown source {source}")
                if ";" in expression or "--" in expression:
                    raise SemanticError(f"metric {metric.name}: forbidden token in expression")
                for placeholder in re.findall(r"{(\w+)}", expression):
                    if placeholder not in self.parameters:
                        raise SemanticError(
                            f"metric {metric.name}: unknown parameter {placeholder}"
                        )

    def choose_source(self, spec: MetricQuerySpec) -> str:
        """Return the first source that supports every metric, dimension and filter."""
        for name in spec.metrics:
            if name not in self.metrics:
                raise SemanticError(f"unknown metric {name!r}")
        needed_dims = list(spec.dimensions) + list(spec.filters)
        for name in needed_dims:
            if name not in self.dimensions:
                raise SemanticError(f"unknown dimension {name!r}")
        for source in self.sources:
            if not all(source in self.metrics[m].expressions for m in spec.metrics):
                continue
            if not all(source in self.dimensions[d].columns for d in needed_dims):
                continue
            if spec.grain and not self.sources[source].date_column:
                continue
            return source
        raise SemanticError(
            "no single source supports this combination of metrics, dimensions and filters"
        )

    def compile(self, spec: MetricQuerySpec) -> tuple[str, dict[str, Any]]:
        """Compile to (sql, params) using psycopg named placeholders."""
        source_name = self.choose_source(spec)
        source = self.sources[source_name]
        params: dict[str, Any] = {}
        select: list[str] = []
        group_by: list[str] = []

        if spec.grain:
            if not source.date_column:
                raise SemanticError("grain requires a date filterable source")
            expr = f"date_trunc('{spec.grain}', {source.date_column})::date"
            select.append(f"{expr} AS period")
            group_by.append(str(len(select)))
        for dim in spec.dimensions:
            select.append(f"{self.dimensions[dim].columns[source_name]} AS {dim}")
            group_by.append(str(len(select)))

        values = {k: p.default for k, p in self.parameters.items()} | spec.parameters
        for name in spec.metrics:
            expression = self.metrics[name].expressions[source_name]
            for key in re.findall(r"{(\w+)}", expression):
                expression = expression.replace("{" + key + "}", repr(float(values[key])))
            select.append(f"{expression} AS {name}")

        where: list[str] = []
        for i, (dim, values_in) in enumerate(spec.filters.items()):
            column = self.dimensions[dim].columns[source_name]
            params[f"f{i}"] = list(values_in)
            where.append(f"{column} = ANY(%(f{i})s)")
        if spec.date_from or spec.date_to:
            if not source.date_column:
                raise SemanticError(f"source {source_name} is not date filterable")
            if spec.date_from:
                params["date_from"] = spec.date_from
                where.append(f"{source.date_column} >= %(date_from)s")
            if spec.date_to:
                params["date_to"] = spec.date_to
                where.append(f"{source.date_column} <= %(date_to)s")

        sql = f"SELECT {', '.join(select)} FROM {source.relation}"
        if where:
            sql += " WHERE " + " AND ".join(where)
        if group_by:
            sql += " GROUP BY " + ", ".join(group_by)
        order = self._order_clause(spec, bool(spec.grain), len(group_by))
        if order:
            sql += " ORDER BY " + order
        sql += f" LIMIT {int(spec.limit)}"
        return sql, params

    def _order_clause(self, spec: MetricQuerySpec, has_period: bool, groups: int) -> str:
        if spec.order_by:
            allowed = {*spec.metrics, *spec.dimensions, "period"}
            if spec.order_by not in allowed:
                raise SemanticError(f"order_by {spec.order_by!r} is not selected")
            return f"{spec.order_by} {'DESC' if spec.descending else 'ASC'} NULLS LAST"
        if has_period:
            return "period"
        return ", ".join(str(i + 1) for i in range(groups))
