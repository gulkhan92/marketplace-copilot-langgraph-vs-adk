"""Deterministic composition of the final answer from worker results. Numbers come only from
worker data, charts are built here and never by a model."""

from __future__ import annotations

from datetime import date
from typing import Any

from .schemas import (
    ChartSpec,
    Citation,
    Fact,
    FinalAnswer,
    Language,
    SupervisorPlan,
    WorkerName,
    WorkerResult,
)
from .semantic import SemanticLayer

PT_LABELS = {
    "gmv": "GMV", "orders": "Pedidos", "avg_order_value": "Ticket medio",
    "net_revenue": "Receita liquida", "freight_revenue": "Receita de frete",
    "unique_customers": "Clientes unicos", "items_sold": "Itens vendidos",
    "on_time_rate": "Taxa de entrega no prazo", "avg_review_score": "Nota media das avaliacoes",
    "delivery_days": "Prazo medio de entrega (dias)", "repeat_rate": "Taxa de clientes recorrentes",
    "low_score_share": "Parcela de avaliacoes de 1 e 2 estrelas",
}  # fmt: skip
UNIT = {
    "currency_brl": "currency_brl", "integer": "integer", "percent": "percent",
    "decimal_1": "days", "decimal_2": "score",
}  # fmt: skip
TEXT = {
    "en": {
        "seller_scope": "Figures cover your seller account only.",
        "indicative": "Indicative only: a statistical projection of past monthly values, not a commitment.",
        "no_data": "No data matched the request.",
        "failed": "I could not complete this request. Please rephrase it or narrow the period.",
        "change": "{a} versus {b}: {change} change",
        "reviews_note": "Reviews are written in Portuguese; quoted phrases are machine translations.",
        "follow_ups": ["Break this down by state.", "Compare with the previous period.", "What do reviews say about this?"],
    },
    "pt": {
        "seller_scope": "Os valores cobrem apenas a sua conta de vendedor.",
        "indicative": "Apenas indicativo: uma projecao estatistica dos valores mensais passados, nao um compromisso.",
        "no_data": "Nenhum dado correspondeu ao pedido.",
        "failed": "Nao consegui concluir este pedido. Reformule ou reduza o periodo.",
        "change": "{a} em comparacao com {b}: variacao de {change}",
        "reviews_note": "As avaliacoes estao em portugues.",
        "follow_ups": ["Detalhe por estado.", "Compare com o periodo anterior.", "O que as avaliacoes dizem?"],
    },
}  # fmt: skip


def number(value: float, decimals: int, language: Language) -> str:
    text = f"{value:,.{decimals}f}"
    if language == "pt":
        text = text.replace(",", "X").replace(".", ",").replace("X", ".")
    return text


def format_value(value: Any, fmt: str, language: Language) -> str:
    if value is None:
        return "n/a"
    value = float(value)
    if fmt == "currency_brl":
        return "R$ " + number(value, 2, language)
    if fmt == "percent":
        return number(value * 100, 1, language) + "%"
    if fmt == "integer":
        return number(value, 0, language)
    if fmt == "decimal_1":
        return number(value, 1, language)
    return number(value, 2, language)


def label(layer: SemanticLayer, metric: str, language: Language) -> str:
    if language == "pt" and metric in PT_LABELS:
        return PT_LABELS[metric]
    return layer.metrics[metric].label if metric in layer.metrics else metric


def period_text(result: WorkerResult, language: Language) -> str:
    spec = result.spec
    if not spec or not (spec.date_from or spec.date_to):
        return ""
    a = spec.date_from.isoformat() if spec.date_from else "..."
    b = spec.date_to.isoformat() if spec.date_to else "..."
    return f" ({a} a {b})" if language == "pt" else f" ({a} to {b})"


def _analytics_section(
    result: WorkerResult, layer: SemanticLayer, language: Language
) -> tuple[str, list[ChartSpec], list[Fact]]:
    spec = result.spec
    if spec is None:
        return TEXT[language]["failed"], [], []
    facts: list[Fact] = []
    metrics = [m for m in spec.metrics if m in layer.metrics]
    dims = ["period"] * bool(spec.grain) + list(spec.dimensions)
    rows = result.rows
    if not rows:
        return TEXT[language]["no_data"], [], facts
    if not dims and len(rows) == 1:
        lines = []
        for metric in metrics:
            fmt = layer.metrics[metric].format
            value = rows[0].get(metric)
            facts.append(
                Fact(
                    name=metric,
                    value=float(value) if value is not None else 0.0,
                    unit=UNIT.get(fmt, "text"),
                )
            )  # type: ignore[arg-type]
            lines.append(
                f"**{label(layer, metric, language)}**{period_text(result, language)}: {format_value(value, fmt, language)}"
            )
        return "\n".join(lines), [], facts
    shown = rows[:10]
    header = " | ".join([*(d for d in dims), *(label(layer, m, language) for m in metrics)])
    table = [f"| {header} |", "|" + "---|" * (len(dims) + len(metrics))]
    for row in shown:
        cells = [str(row.get(d, "")) for d in dims]
        for metric in metrics:
            fmt = layer.metrics[metric].format
            value = row.get(metric)
            key = "/".join(str(row.get(d, "")) for d in dims)
            if value is not None:
                facts.append(
                    Fact(name=f"{metric}[{key}]", value=float(value), unit=UNIT.get(fmt, "text"))
                )  # type: ignore[arg-type]
            cells.append(format_value(value, fmt, language))
        table.append("| " + " | ".join(cells) + " |")
    first_metric = metrics[0]
    chart = ChartSpec(
        kind="line" if spec.grain else "bar",
        title=label(layer, first_metric, language),
        x=dims[0],
        y=first_metric,
        unit=layer.metrics[first_metric].format,
        points=[{"x": str(r.get(dims[0], "")), "y": r.get(first_metric)} for r in shown],
    )
    return "\n".join(table) + period_text(result, language), [chart], facts


def _comparison(
    results: list[WorkerResult], layer: SemanticLayer, language: Language
) -> tuple[str, list[Fact]]:
    """Adds the relative change when two single-value results use the same metric."""
    singles = [
        r
        for r in results
        if r.worker == "analytics"
        and r.status == "ok"
        and r.spec
        and len(r.spec.metrics) == 1
        and not r.spec.dimensions
        and not r.spec.grain
        and len(r.rows) == 1
    ]
    if len(singles) != 2 or singles[0].spec.metrics != singles[1].spec.metrics:  # type: ignore[union-attr]
        return "", []
    metric = singles[0].spec.metrics[0]  # type: ignore[union-attr]
    a, b = (r.rows[0].get(metric) for r in singles)
    if not a or b is None:
        return "", []
    change = (float(b) - float(a)) / float(a)
    text = TEXT[language]["change"].format(
        a=period_text(singles[1], language).strip(" ()") or "B",
        b=period_text(singles[0], language).strip(" ()") or "A",
        change=number(change * 100, 1, language) + "%",
    )
    return f"**{text}**", [Fact(name=f"{metric}_relative_change", value=change, unit="percent")]


def compose_answer(
    plan: SupervisorPlan,
    results: list[WorkerResult],
    layer: SemanticLayer,
    *,
    seller_scope: bool = False,
    narrative: dict[str, str] | None = None,
) -> tuple[FinalAnswer, list[Fact], list[Citation]]:
    """Builds the answer, the facts it may quote and the citations it may reference.

    `narrative` maps a task id to model written text that replaces the deterministic prose of
    the review and forecast sections. It is verified like everything else."""
    language: Language = plan.language
    text = TEXT[language]
    narrative = narrative or {}
    sections: list[str] = []
    charts: list[ChartSpec] = []
    facts: list[Fact] = []
    citations: list[Citation] = []
    route: list[WorkerName] = []
    indicative = False
    ok_results = [r for r in results if r.status == "ok"]
    for result in results:
        if result.worker not in route:
            route.append(result.worker)
        if result.status == "error":
            sections.append(
                f"{text['failed']}"
                if len(results) == 1
                else f"- {result.worker}: {result.error or text['failed']}"
            )
            continue
        if result.status == "empty":
            sections.append(text["no_data"])
            continue
        if result.worker == "analytics" and result.spec is not None:
            body, cs, fs = _analytics_section(result, layer, language)
            sections.append(body)
            charts += cs
            facts += fs
        elif result.worker == "reviews":
            prose = narrative.get(result.task_id) or result.summary
            sections.append(prose)
            facts += result.facts
            for c in result.citations:
                if c.review_id not in {x.review_id for x in citations}:
                    citations.append(c)
            if result.citations:
                refs = ", ".join(f"review #{c.review_id}" for c in result.citations[:3])
                sections.append(f"({refs})")
                sections.append(text["reviews_note"])
        elif result.worker == "forecast":
            indicative = True
            prose = narrative.get(result.task_id) or result.summary
            sections.append(prose)
            facts += result.facts
            points = [{"x": r["period"], "y": r.get("value")} for r in result.rows]
            if points:
                charts.append(
                    ChartSpec(
                        kind="line",
                        title="Forecast" if language == "en" else "Previsao",
                        x="period",
                        y="value",
                        unit="currency_brl",
                        points=points,
                    )
                )
            sections.append(text["indicative"])
    change_text, change_facts = _comparison(results, layer, language)
    if change_text:
        sections.append(change_text)
        facts += change_facts
    if not ok_results:
        answer = FinalAnswer(
            language=language, markdown=text["failed"], route=route, status="failed"
        )
        return answer, [], []
    if seller_scope:
        sections.append(text["seller_scope"])
    answer = FinalAnswer(
        language=language,
        markdown="\n\n".join(s for s in sections if s),
        route=route,
        charts=charts,
        citations=citations,
        follow_ups=text["follow_ups"],
        indicative_only=indicative,
        status="answered",
    )
    return answer, facts, citations


def refusal_answer(language: Language, reason: str) -> FinalAnswer:
    prefix = "Nao posso ajudar com isso: " if language == "pt" else "I cannot help with that: "
    return FinalAnswer(language=language, markdown=prefix + reason, status="refused")


def clarify_answer(language: Language, question: str) -> FinalAnswer:
    return FinalAnswer(language=language, markdown=question, status="clarify")


def today_iso() -> str:
    return date.today().isoformat()
