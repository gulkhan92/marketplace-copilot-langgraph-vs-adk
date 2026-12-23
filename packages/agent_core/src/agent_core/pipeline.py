"""Reference pipeline built only from agent_core. It is the sanity baseline for the framework
implementations: guard, supervisor plan, workers, composer, verifier.

Orchestration is Mode A: the supervisor emits a validated plan and the pipeline executes it."""

from __future__ import annotations

import json
import logging
import sys
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ValidationError

from . import composer
from .fewshot import FewShotStore
from .guards import BLOCKED_COLUMNS, check_input, detect_language, scrub, untrusted, verify_answer
from .llm import ChatModel, LLMError, extract_json, format_validation_error, generate_validated
from .prompt_store import load_prompt
from .recorder import RunRecorder
from .router import IntentRouter, plan_from_route, review_search_terms
from .schemas import (
    Citation,
    Fact,
    FinalAnswer,
    RunContext,
    Slots,
    SupervisorPlan,
    TraceEvent,
    WorkerResult,
    WorkerTask,
)
from .semantic import MetricQuerySpec
from .telemetry import instrument_chat
from .tools import (
    ReviewFilters,
    ReviewStats,
    ToolEnv,
    ToolError,
    TopicSummary,
    forecast_facts,
    forecast_revenue,
    get_review_stats,
    get_review_topics,
    list_metrics,
    run_guarded_sql,
    run_metric_query,
    search_reviews,
)

LANGUAGE_NAMES = {"en": "English", "pt": "Portuguese"}
EXEMPT_CONSTANTS = [80.0, 95.0]  # interval levels printed in forecast answers
UNIT_BY_FORMAT = {"currency_brl": "currency_brl", "integer": "integer", "percent": "percent"}


def plan_detail(plan: SupervisorPlan) -> dict[str, Any]:
    """What a plan trace event carries, so a client can show the plan as soon as it exists."""
    return {
        "language": plan.language,
        "rephrased_query": plan.rephrased_query[:300],
        "tasks": [
            {"task_id": t.task_id, "worker": t.worker, "instruction": t.instruction[:200]}
            for t in plan.tasks
        ],
    }


@dataclass
class PipelineConfig:
    spec_repairs: int = 2
    sql_fallback: bool = True
    composer_llm: bool = False
    review_llm: bool = True
    forecast_llm: bool = False
    enforce_slots: bool = True
    thinking: bool | None = None
    max_tokens: int = 700


@dataclass
class RunResult:
    answer: FinalAnswer
    plan: SupervisorPlan | None
    results: list[WorkerResult]
    trace: list[TraceEvent]
    metrics: dict[str, Any]
    plan_source: str  # "llm", "fallback_router" or "guard"
    guard_category: str | None = None
    verified: bool = True
    facts: list[Fact] = field(default_factory=list)
    extras: dict[str, Any] = field(default_factory=dict)


class ReviewSummary(BaseModel):
    summary: str
    themes: list[str] = []
    cited_review_ids: list[int] = []


class ReviewEvidence(BaseModel):
    """What the review tools returned for one task."""

    stats: ReviewStats
    citations: list[Citation]
    topics: list[TopicSummary]


class AgentPipeline:
    def __init__(
        self,
        llm: ChatModel,
        env: ToolEnv,
        *,
        router: IntentRouter | None = None,
        fewshot: FewShotStore | None = None,
        config: PipelineConfig | None = None,
        categories: list[str] | None = None,
    ) -> None:
        self.llm = instrument_chat(llm)
        self.env = env
        self.router = router
        self.fewshot = fewshot or FewShotStore([])
        self.config = config or PipelineConfig()
        self.categories = categories or []
        self._columns: dict[str, list[str]] | None = None

    # ---------------------------------------------------------------------------------------
    def run(self, question: str, ctx: RunContext) -> RunResult:
        rec = RunRecorder()
        guard = check_input(question, ctx.role)
        rec.add(
            "guard",
            "input_guard",
            ok=guard.allowed,
            category=guard.category,
            flags=",".join(guard.flags),
        )
        if not guard.allowed:
            language = detect_language(question)
            answer = composer.refusal_answer(language, guard.reason or "request refused")
            return RunResult(answer, None, [], rec.events, rec.summary(), "guard", guard.category)

        plan, source = self._plan(guard.text, ctx, rec)
        if plan.action == "refuse":
            answer = composer.refusal_answer(plan.language, plan.refusal_reason or "")
            return RunResult(answer, plan, [], rec.events, rec.summary(), source)
        if plan.action == "clarify":
            answer = composer.clarify_answer(plan.language, plan.clarification_question or "")
            return RunResult(answer, plan, [], rec.events, rec.summary(), source)

        results = [self._run_task(task, plan, ctx, rec) for task in plan.tasks]
        answer, verified, facts = self._compose(guard.text, plan, results, ctx, rec)
        return RunResult(
            answer, plan, results, rec.events, rec.summary(), source, verified=verified, facts=facts
        )

    # Supervisor ----------------------------------------------------------------------------
    def _plan(self, question: str, ctx: RunContext, rec: RunRecorder) -> tuple[SupervisorPlan, str]:
        try:
            return self.plan_with_llm(question, ctx, rec), "llm"
        except LLMError as exc:
            return self.plan_fallback(question, rec, str(exc)), "fallback_router"

    def plan_with_llm(self, question: str, ctx: RunContext, rec: RunRecorder) -> SupervisorPlan:
        """Supervisor call with validation and repair. Raises LLMError when no valid plan results."""
        layer = self.env.layer
        start, end = self._data_period(ctx)
        prompt = load_prompt("supervisor").render(
            data_start=start,
            data_end=end,
            today=date.today().isoformat(),
            metric_names=", ".join(layer.metrics),
            schema=json.dumps(SupervisorPlan.model_json_schema(), separators=(",", ":")),
            examples="",
        )
        messages = [{"role": "system", "content": prompt}, {"role": "user", "content": question}]
        generated = generate_validated(
            self.llm,
            SupervisorPlan,
            messages,
            recorder=rec,
            step="supervisor",
            repairs=2,
            max_tokens=self.config.max_tokens,
            thinking=self.config.thinking,
        )
        plan = self._clean_plan(generated.value)
        rec.add(
            "plan",
            "supervisor_plan",
            action=plan.action,
            workers=",".join(t.worker for t in plan.tasks),
            **plan_detail(plan),
        )
        return plan

    def plan_fallback(self, question: str, rec: RunRecorder, reason: str) -> SupervisorPlan:
        """The plan from rules and the embedding router, used when the supervisor model fails."""
        rec.add("fallback", "router", ok=True, reason=reason[:200])
        if self.router is None:
            return SupervisorPlan(
                action="clarify",
                language=detect_language(question),
                rephrased_query=question[:480],
                clarification_question="Could you rephrase the question?",
            )
        decision = self.router.route(question)
        plan = plan_from_route(question, decision, self.categories)
        rec.add(
            "plan",
            "router_decision",
            intent=decision.intent,
            method=decision.method,
            confidence=decision.confidence,
            action=plan.action,
            **plan_detail(plan),
        )
        return plan

    def _clean_plan(self, plan: SupervisorPlan) -> SupervisorPlan:
        """Drops slot values the system does not know instead of passing them to workers."""
        known = set(self.env.layer.metrics)
        for task in plan.tasks:
            if task.slots.metric not in known:
                task.slots.metric = None
            task.slots.state = [s.upper() for s in task.slots.state if len(s) == 2]
        return plan

    def _data_period(self, ctx: RunContext) -> tuple[str, str]:
        try:
            from .tools import scoped_connection

            with scoped_connection(self.env, ctx, "agent_ro") as conn:
                row = conn.execute(
                    "SELECT min(purchase_date) AS a, max(purchase_date) AS b FROM "
                    + self.env.layer.sources["orders"].relation
                ).fetchone()
            if row and row["a"]:
                return row["a"].isoformat(), row["b"].isoformat()
        except Exception as exc:  # noqa: BLE001
            logging.getLogger(__name__).debug("data period unavailable: %s", type(exc).__name__)
        return "2016-09-04", "2018-10-17"

    # Workers -------------------------------------------------------------------------------
    def _run_task(
        self, task: WorkerTask, plan: SupervisorPlan, ctx: RunContext, rec: RunRecorder
    ) -> WorkerResult:
        with rec.timed("worker", f"worker:{task.worker}", task=task.task_id):
            try:
                if task.worker == "analytics":
                    return self._analytics(task, ctx, rec)
                if task.worker == "reviews":
                    return self._reviews(task, plan, ctx, rec)
                return self._forecast(task, plan, ctx, rec)
            except ToolError as exc:
                rec.add("error", f"tool_error:{task.worker}", ok=False, error=str(exc))
                return WorkerResult(
                    task_id=task.task_id, worker=task.worker, status="error", error=str(exc)
                )
            except Exception as exc:  # a worker must never take the run down
                rec.add("error", f"worker_error:{task.worker}", ok=False, error=type(exc).__name__)
                return WorkerResult(
                    task_id=task.task_id,
                    worker=task.worker,
                    status="error",
                    error="The worker failed.",
                )

    def run_task(
        self, task: WorkerTask, plan: SupervisorPlan, ctx: RunContext, rec: RunRecorder
    ) -> WorkerResult:
        """Runs one task with the framework-neutral worker logic."""
        return self._run_task(task, plan, ctx, rec)

    def compose(
        self,
        question: str,
        plan: SupervisorPlan,
        results: list[WorkerResult],
        ctx: RunContext,
        rec: RunRecorder,
    ) -> tuple[FinalAnswer, bool, list[Fact]]:
        return self._compose(question, plan, results, ctx, rec)

    def _tool(self, rec: RunRecorder, name: str, fn: Any, *args: Any, **kwargs: Any) -> Any:
        with rec.timed("tool", name):
            return fn(*args, env=self.env, **kwargs)

    # analytics
    def _catalog_text(self, ctx: RunContext) -> tuple[str, str]:
        entries = list_metrics(ctx, self.env)
        metrics = "\n".join(f"- {e.name}: {e.description}" for e in entries)
        dims = ", ".join(sorted(self.env.layer.dimensions))
        return metrics, dims

    def _apply_slots(
        self, spec: MetricQuerySpec, slots: Slots, rec: RunRecorder
    ) -> MetricQuerySpec:
        """Fills filters and dates the plan fixed but the model left out. Values the model chose
        are kept unless they contradict a slot."""
        update: dict[str, Any] = {}
        filters = {k: list(v) for k, v in spec.filters.items()}
        for dim, values in (
            ("state", slots.state),
            ("category", slots.category),
            ("seller_id", slots.seller_id),
        ):
            if values and filters.get(dim) != list(values) and dim in self.env.layer.dimensions:
                filters[dim] = list(values)
        if filters != spec.filters:
            update["filters"] = filters
        if slots.date_from and spec.date_from != slots.date_from:
            update["date_from"] = slots.date_from
        if slots.date_to and spec.date_to != slots.date_to:
            update["date_to"] = slots.date_to
        if update:
            rec.add("plan", "slots_applied", fields=",".join(update))
            return spec.model_copy(update=update)
        return spec

    def analytics_messages(self, task: WorkerTask, ctx: RunContext) -> list[dict[str, Any]]:
        """The first prompt of the analytics worker."""
        metrics_text, dims = self._catalog_text(ctx)
        examples = FewShotStore.render(self.fewshot.retrieve(task.instruction))
        prompt = load_prompt("analytics_spec").render(
            instruction=task.instruction,
            slots=json.dumps(task.slots.model_dump(mode="json", exclude_defaults=True)),
            metrics=metrics_text,
            dimensions=dims,
            schema=json.dumps(MetricQuerySpec.model_json_schema(), separators=(",", ":")),
            examples=examples,
        )
        return [{"role": "user", "content": prompt}]

    def analytics_attempt(
        self, task: WorkerTask, ctx: RunContext, rec: RunRecorder, messages: list[dict[str, Any]]
    ) -> tuple[WorkerResult | None, str, str]:
        """One model call and, if its output is a valid spec, one tool call. Returns the result
        (None on failure), the error text and the raw reply (for the repair message)."""
        response = self.llm.chat(
            messages,
            max_tokens=self.config.max_tokens,
            thinking=self.config.thinking,
            json_output=True,
        )
        rec.add(
            "llm",
            "analytics_spec",
            duration_ms=response.latency_ms,
            tokens_in=response.tokens_in,
            tokens_out=response.tokens_out,
        )
        try:
            spec = MetricQuerySpec.model_validate(extract_json(response.text))
            if self.config.enforce_slots:
                spec = self._apply_slots(spec, task.slots, rec)
            result = self._tool(rec, "run_metric_query", run_metric_query, ctx, spec)
            return self._analytics_result(task, result.rows, spec, "spec"), "", response.text
        except (ValueError, ValidationError, ToolError) as exc:
            error = format_validation_error(exc) if isinstance(exc, ValidationError) else str(exc)
            rec.add("error", "analytics_spec:invalid", ok=False, error=error[:200])
            return None, error, response.text

    @staticmethod
    def repair_messages(
        messages: list[dict[str, Any]], reply: str, error: str
    ) -> list[dict[str, Any]]:
        repair = load_prompt("repair").render(errors=error)
        return [
            *messages,
            {"role": "assistant", "content": reply},
            {"role": "user", "content": repair},
        ]

    def _analytics(self, task: WorkerTask, ctx: RunContext, rec: RunRecorder) -> WorkerResult:
        messages = self.analytics_messages(task, ctx)
        last_error = ""
        for attempt in range(self.config.spec_repairs + 1):
            result, last_error, reply = self.analytics_attempt(task, ctx, rec, messages)
            if result is not None:
                return result
            if attempt < self.config.spec_repairs:
                rec.retry("analytics_spec")
                messages = self.repair_messages(messages, reply, last_error)
        if self.config.sql_fallback:
            rec.add("fallback", "guarded_sql", reason=last_error[:200])
            return self._sql_fallback(task, ctx, rec)
        return WorkerResult(
            task_id=task.task_id,
            worker="analytics",
            status="error",
            error=last_error or "No valid query.",
        )

    def _analytics_result(
        self, task: WorkerTask, rows: list[dict[str, Any]], spec: MetricQuerySpec | None, path: str
    ) -> WorkerResult:
        return WorkerResult(
            task_id=task.task_id,
            worker="analytics",
            status="ok" if rows else "empty",
            rows=rows,
            spec=spec,
            path=path,  # type: ignore[arg-type]
        )

    def _view_columns(self) -> dict[str, list[str]]:
        if self._columns is None:
            with self.env.connect("agent_ro") as conn:
                rows = conn.execute(
                    "SELECT c.relname AS rel, a.attname AS col FROM pg_attribute a "
                    "JOIN pg_class c ON c.oid = a.attrelid JOIN pg_namespace n ON n.oid = c.relnamespace "
                    "WHERE n.nspname = 'analytics' AND c.relkind = 'v' AND a.attnum > 0 "
                    "AND NOT a.attisdropped ORDER BY c.relname, a.attnum"
                ).fetchall()
            cols: dict[str, list[str]] = {}
            for r in rows:
                if r["col"] not in BLOCKED_COLUMNS:
                    cols.setdefault(f"analytics.{r['rel']}", []).append(r["col"])
            self._columns = cols
        return self._columns

    def sql_messages(self, task: WorkerTask) -> list[dict[str, Any]]:
        schema = "\n".join(
            f"{rel}({', '.join(cols)})" for rel, cols in self._view_columns().items()
        )
        prompt = load_prompt("sql_fallback").render(
            instruction=task.instruction,
            slots=json.dumps(task.slots.model_dump(mode="json", exclude_defaults=True)),
            schema=schema,
        )
        return [{"role": "user", "content": prompt}]

    def sql_draft(self, rec: RunRecorder, messages: list[dict[str, Any]]) -> tuple[str, str]:
        """Asks the model for one statement. Returns the cleaned SQL and the raw reply."""
        response = self.llm.chat(
            messages, max_tokens=self.config.max_tokens, thinking=self.config.thinking
        )
        rec.add(
            "llm",
            "sql_fallback",
            duration_ms=response.latency_ms,
            tokens_in=response.tokens_in,
            tokens_out=response.tokens_out,
        )
        sql = response.text.strip().strip("`")
        if sql.lower().startswith("sql"):
            sql = sql[3:]
        return sql, response.text

    def sql_run(
        self, task: WorkerTask, ctx: RunContext, rec: RunRecorder, sql: str
    ) -> WorkerResult:
        """Runs a statement through the SQL guard. Raises ToolError when it is rejected."""
        result = self._tool(rec, "run_guarded_sql", run_guarded_sql, ctx, sql)
        return self._analytics_result(task, result.rows, None, "sql")

    @staticmethod
    def sql_rejection_messages(
        messages: list[dict[str, Any]], reply: str, error: str
    ) -> list[dict[str, Any]]:
        return [
            *messages,
            {"role": "assistant", "content": reply},
            {
                "role": "user",
                "content": f"The statement was rejected: {error}. Reply with a corrected statement only.",
            },
        ]

    def _sql_fallback(self, task: WorkerTask, ctx: RunContext, rec: RunRecorder) -> WorkerResult:
        messages = self.sql_messages(task)
        error = ""
        for _ in range(2):
            sql, reply = self.sql_draft(rec, messages)
            try:
                return self.sql_run(task, ctx, rec, sql)
            except ToolError as exc:
                error = str(exc)
                rec.add("error", "sql_fallback:rejected", ok=False, error=error[:200])
                messages = self.sql_rejection_messages(messages, reply, error)
        return WorkerResult(
            task_id=task.task_id,
            worker="analytics",
            status="error",
            error=error or "No valid query.",
        )

    # reviews
    def _reviews(
        self, task: WorkerTask, plan: SupervisorPlan, ctx: RunContext, rec: RunRecorder
    ) -> WorkerResult:
        evidence = self.reviews_retrieve(task, ctx, rec)
        return self.reviews_summarize(task, plan, evidence, rec)

    def reviews_retrieve(
        self, task: WorkerTask, ctx: RunContext, rec: RunRecorder
    ) -> ReviewEvidence:
        """The three review tools. The evidence is plain data, so a graph can checkpoint it."""
        flt = ReviewFilters(
            state=task.slots.state,
            category=task.slots.category,
            date_from=task.slots.date_from,
            date_to=task.slots.date_to,
        )
        terms = review_search_terms(task.instruction)
        stats = self._tool(rec, "get_review_stats", get_review_stats, ctx, flt)
        found = self._tool(rec, "search_reviews", search_reviews, ctx, terms, flt, 5)
        topics = self._tool(rec, "get_review_topics", get_review_topics, ctx, flt, 5)
        return ReviewEvidence(stats=stats, citations=found.citations, topics=topics)

    def reviews_summarize(
        self,
        task: WorkerTask,
        plan: SupervisorPlan,
        evidence: ReviewEvidence,
        rec: RunRecorder,
        *,
        summary: ReviewSummary | None = None,
        use_llm: bool = True,
    ) -> WorkerResult:
        """Facts, citations and a grounded summary. A framework that already asked its own model
        passes `summary`; with `use_llm=False` the deterministic summary is used."""
        stats, topics, citations = evidence.stats, evidence.topics, evidence.citations
        facts = [Fact(name="review_count", value=stats.reviews, unit="integer")]
        for name, value, unit in (
            ("avg_review_score", stats.avg_score, "score"),
            ("low_score_share", stats.low_score_share, "percent"),
            ("negative_share", stats.negative_share, "percent"),
            ("positive_share", stats.positive_share, "percent"),
        ):
            if value is not None:
                facts.append(Fact(name=name, value=value, unit=unit))  # type: ignore[arg-type]
        for t in topics:
            facts.append(
                Fact(
                    name=f"topic_reviews[{t.label or t.topic_id}]", value=t.reviews, unit="integer"
                )
            )
        if not citations:
            return WorkerResult(task_id=task.task_id, worker="reviews", status="empty", facts=facts)
        text, cited = self._summarize_reviews(
            task, plan, citations, stats, topics, rec, given=summary, use_llm=use_llm
        )
        chosen = [c for c in citations if c.review_id in cited] or citations[:3]
        return WorkerResult(
            task_id=task.task_id,
            worker="reviews",
            status="ok",
            summary=text,
            facts=facts,
            citations=chosen,
            rows=[t.model_dump() for t in topics],
            path="tools",
        )

    def review_stats_text(self, stats: Any) -> str:
        return (
            f"{stats.reviews} written reviews"
            + (f", average score {stats.avg_score:.2f}" if stats.avg_score is not None else "")
            + (
                f", {stats.low_score_share * 100:.1f}% with 1 or 2 stars"
                if stats.low_score_share is not None
                else ""
            )
        )

    def review_summary_prompt(
        self, task: WorkerTask, plan: SupervisorPlan, citations: list[Citation], stats: Any
    ) -> str:
        block = "\n".join(
            f"(score {c.score}) {untrusted(c.excerpt, c.review_id)}" for c in citations
        )
        return load_prompt("review_summary").render(
            language_name=LANGUAGE_NAMES[plan.language],
            instruction=task.instruction,
            reviews=block,
            stats=self.review_stats_text(stats),
        )

    def _summarize_reviews(
        self,
        task: WorkerTask,
        plan: SupervisorPlan,
        citations: list[Citation],
        stats: Any,
        topics: list[Any],
        rec: RunRecorder,
        *,
        given: ReviewSummary | None = None,
        use_llm: bool = True,
    ) -> tuple[str, list[int]]:
        language = plan.language
        known = {c.review_id for c in citations}
        if given is not None:
            return scrub(given.summary), [i for i in given.cited_review_ids if i in known]
        if use_llm and self.config.review_llm:
            prompt = self.review_summary_prompt(task, plan, citations, stats)
            try:
                generated = generate_validated(
                    self.llm,
                    ReviewSummary,
                    [{"role": "user", "content": prompt}],
                    recorder=rec,
                    step="review_summary",
                    repairs=1,
                    max_tokens=self.config.max_tokens,
                    thinking=self.config.thinking,
                )
                summary = scrub(generated.value.summary)
                cited = [i for i in generated.value.cited_review_ids if i in known]
                return summary, cited
            except LLMError:
                rec.add("fallback", "review_summary_deterministic")
        return self.deterministic_review_summary(language, citations, topics), [
            c.review_id for c in citations[:3]
        ]

    @staticmethod
    def deterministic_review_summary(
        language: str, citations: list[Citation], topics: list[Any]
    ) -> str:
        top = "; ".join((t.label or ", ".join(t.keywords[:2])) for t in topics[:3])
        if topics:
            return (
                f"Retrieved {len(citations)} matching reviews. Most common topics: {top}."
                if language == "en"
                else f"Foram recuperadas {len(citations)} avaliacoes. Topicos mais comuns: {top}."
            )
        return (
            f"Retrieved {len(citations)} matching reviews."
            if language == "en"
            else f"Foram recuperadas {len(citations)} avaliacoes."
        )

    # forecast
    def _forecast(
        self, task: WorkerTask, plan: SupervisorPlan, ctx: RunContext, rec: RunRecorder
    ) -> WorkerResult:
        return self.forecast_with(task, plan, ctx, rec)

    def forecast_with(
        self,
        task: WorkerTask,
        plan: SupervisorPlan,
        ctx: RunContext,
        rec: RunRecorder,
        *,
        metric: str | None = None,
        horizon: int | None = None,
        filters: dict[str, list[str]] | None = None,
    ) -> WorkerResult:
        """The forecast worker. Values the plan fixed (slots) win over the arguments a model
        chose, as for metric queries."""
        metric = task.slots.metric or metric
        metric = metric if metric in ("gmv", "net_revenue", "orders") else "gmv"
        horizon = task.slots.horizon_months or horizon or 3
        slot_filters = {
            k: v for k, v in (("state", task.slots.state), ("category", task.slots.category)) if v
        }
        filters = {**(filters or {}), **slot_filters}
        out = self._tool(
            rec, "forecast_revenue", forecast_revenue, ctx, metric, horizon, filters or None
        )
        fmt = self.env.layer.metrics[metric].format
        unit = UNIT_BY_FORMAT.get(fmt, "text")
        facts = forecast_facts(out, unit)
        label = composer.label(self.env.layer, metric, plan.language)
        lines = [
            f"- {r['period'][:7]}: {composer.format_value(r['value'], fmt, plan.language)} "
            f"({composer.format_value(r['lower_80'], fmt, plan.language)} - {composer.format_value(r['upper_80'], fmt, plan.language)})"
            for r in out.forecast
        ]
        head = f"**{label}**" + (
            " - projecao mensal (intervalo de 80%):"
            if plan.language == "pt"
            else " - monthly projection (80% interval):"
        )
        summary = head + "\n" + "\n".join(lines)
        rows = [{**r, "metric": metric} for r in out.forecast]
        return WorkerResult(
            task_id=task.task_id,
            worker="forecast",
            status="ok",
            summary=summary,
            facts=facts,
            rows=rows,
            path="forecast",
        )

    # Composition ---------------------------------------------------------------------------
    def _compose(
        self,
        question: str,
        plan: SupervisorPlan,
        results: list[WorkerResult],
        ctx: RunContext,
        rec: RunRecorder,
    ) -> tuple[FinalAnswer, bool, list[Fact]]:
        answer, facts, citations = self.compose_draft(question, plan, results, ctx, rec)
        return self.verify_final(question, plan, results, answer, facts, citations, rec)

    def compose_draft(
        self,
        question: str,
        plan: SupervisorPlan,
        results: list[WorkerResult],
        ctx: RunContext,
        rec: RunRecorder,
    ) -> tuple[FinalAnswer, list[Fact], list[Citation]]:
        """Deterministic composition, optionally polished by the model (the polish is checked
        against the facts and dropped when it fails)."""
        seller = ctx.role == "seller"
        with rec.timed("compose", "compose"):
            answer, facts, citations = composer.compose_answer(
                plan, results, self.env.layer, seller_scope=seller
            )
        if answer.status == "answered" and self.config.composer_llm:
            polished = self._polish(question, plan, answer, facts, citations, rec)
            if polished is not None:
                answer = polished
        return answer, facts, citations

    def verify_final(
        self,
        question: str,
        plan: SupervisorPlan,
        results: list[WorkerResult],
        answer: FinalAnswer,
        facts: list[Fact],
        citations: list[Citation],
        rec: RunRecorder,
    ) -> tuple[FinalAnswer, bool, list[Fact]]:
        """Checks every number and citation against the facts. A failed answer is replaced by a
        safe message. Text is scrubbed of personal data."""
        verification = verify_answer(answer, facts, citations, self._exempt_numbers(question, plan))
        rec.add(
            "verify",
            "verify",
            ok=verification.ok,
            unmatched=",".join(verification.unmatched_numbers[:5]),
        )
        if not verification.ok:
            rec.add("fallback", "safe_answer", reason="verification failed")
            safe = FinalAnswer(
                language=plan.language,
                status="failed",
                route=answer.route,
                markdown=composer.TEXT[plan.language]["failed"],
            )
            return safe, False, facts
        allowed_ids = {
            str(r.get("seller_id")) for res in results for r in res.rows if r.get("seller_id")
        }
        answer.markdown = scrub(answer.markdown, allowed_ids)
        return answer, True, facts

    def _polish(
        self,
        question: str,
        plan: SupervisorPlan,
        answer: FinalAnswer,
        facts: list[Fact],
        citations: list[Citation],
        rec: RunRecorder,
    ) -> FinalAnswer | None:
        prompt = load_prompt("composer").render(
            language_name=LANGUAGE_NAMES[plan.language],
            question=question,
            findings=answer.markdown,
        )
        try:
            response = self.llm.chat(
                [{"role": "user", "content": prompt}],
                max_tokens=self.config.max_tokens,
                thinking=self.config.thinking,
            )
        except LLMError:
            return None
        rec.add(
            "llm",
            "composer",
            duration_ms=response.latency_ms,
            tokens_in=response.tokens_in,
            tokens_out=response.tokens_out,
        )
        candidate = answer.model_copy(update={"markdown": response.text.strip()})
        check = verify_answer(candidate, facts, citations, self._exempt_numbers(question, plan))
        rec.add(
            "verify",
            "verify_polished",
            ok=check.ok,
            unmatched=",".join(check.unmatched_numbers[:5]),
        )
        if check.ok:
            return candidate
        rec.add("fallback", "deterministic_composer", reason="polished text failed verification")
        return None

    @staticmethod
    def _exempt_numbers(question: str, plan: SupervisorPlan) -> list[float]:
        import re

        values = [float(m) for m in re.findall(r"\d+(?:\.\d+)?", question)] + EXEMPT_CONSTANTS
        for task in plan.tasks:
            if task.slots.horizon_months:
                values.append(float(task.slots.horizon_months))
        return values


def build_default_pipeline(settings: Any, llm: ChatModel | None = None) -> AgentPipeline:
    """The pipeline wired for the local model server, with the intent router and few-shot store.
    Every framework adapter builds its workers from this."""
    from .llm import LLMClient

    env = ToolEnv(settings=settings)
    sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "data" / "scripts"))
    from intent_data import INTENTS

    return AgentPipeline(
        llm or LLMClient(settings),
        env,
        router=IntentRouter(INTENTS),
        fewshot=FewShotStore.from_file(),
    )


def main(argv: list[str] | None = None) -> int:
    """Answers one question with agent_core only: python -m agent_core.pipeline "question" """
    import argparse

    from .config import AgentSettings

    parser = argparse.ArgumentParser(description=main.__doc__)
    parser.add_argument("question")
    parser.add_argument(
        "--role", default="analyst", choices=["admin", "analyst", "seller", "viewer"]
    )
    parser.add_argument("--seller-id")
    parser.add_argument("--json", action="store_true", help="print the full result as JSON")
    args = parser.parse_args(argv)
    pipeline = build_default_pipeline(AgentSettings())
    ctx = RunContext(role=args.role, seller_id=args.seller_id)
    result = pipeline.run(args.question, ctx)
    if args.json:
        print(
            json.dumps(
                {
                    "answer": result.answer.model_dump(mode="json"),
                    "metrics": result.metrics,
                    "plan_source": result.plan_source,
                },
                indent=2,
            )
        )
    else:
        print(result.answer.markdown)
        print(
            f"\n[{result.plan_source}; {result.metrics['llm_calls']} model calls, {result.metrics['tool_calls']} tool calls, {result.metrics['total_ms']} ms]"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
