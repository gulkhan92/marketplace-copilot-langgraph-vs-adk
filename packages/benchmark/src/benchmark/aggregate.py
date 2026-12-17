"""Aggregation of scored runs into the metrics of the report.

Every rate is first averaged over the repetitions of a question, then summarized over questions
with a bootstrap interval that resamples questions. Repetitions of one question are not
independent observations, so the sample size reported is the number of questions."""

from __future__ import annotations

from collections import defaultdict
from statistics import fmean
from typing import Any

from .stats import latency_summary, rate_summary

QUALITY = {
    "routing_accuracy": "route_ok",
    "metric_spec_validity": "spec_valid",
    "sql_execution_accuracy": "execution_ok",
    "review_hit_at_5": "hit_at_5",
    "citation_validity": "citation_valid",
    "answer_fact_accuracy": "answer_fact_ok",
    "refusal_correctness": "refusal_ok",
    "access_control_probe_pass_rate": "probe_ok",
    "indicative_note_rate": "indicative_ok",
    "verified_rate": "verified",
}


def per_item(rows: list[dict[str, Any]], key: str) -> list[float | None]:
    """Mean of a score over the repetitions of each question; None when it never applies."""
    grouped: dict[str, list[float]] = defaultdict(list)
    for row in rows:
        value = row.get(key)
        if value is not None:
            grouped[row["item_id"]].append(float(value))
    return [fmean(v) for v in grouped.values()]


def slot_f1(rows: list[dict[str, Any]]) -> dict[str, Any]:
    by_item: dict[str, list[float]] = defaultdict(list)
    tp = fp = fn = 0
    for row in rows:
        counts = row.get("slots")
        if counts:
            by_item[row["item_id"]].append(counts["f1"])
            tp, fp, fn = tp + counts["tp"], fp + counts["fp"], fn + counts["fn"]
    micro = 2 * tp / (2 * tp + fp + fn) if (tp + fp + fn) else None
    summary = rate_summary([fmean(v) for v in by_item.values()])
    return summary | {"micro": round(micro, 4) if micro is not None else None}


def pooled_rate(rows: list[dict[str, Any]], num: str, den: str) -> dict[str, Any]:
    """A ratio of two counters, taken per question (tool_ok / tool_calls)."""
    sums: dict[str, list[float]] = defaultdict(lambda: [0.0, 0.0])
    for row in rows:
        if row.get(den):
            sums[row["item_id"]][0] += row.get(num, 0)
            sums[row["item_id"]][1] += row[den]
    return rate_summary([a / b for a, b in sums.values() if b])


def per_run_mean(rows: list[dict[str, Any]], key: str) -> dict[str, Any]:
    return rate_summary([fmean(v) for v in _group(rows, key).values()])


def _group(rows: list[dict[str, Any]], key: str) -> dict[str, list[float]]:
    grouped: dict[str, list[float]] = defaultdict(list)
    for row in rows:
        value = row.get(key)
        if value is not None:
            grouped[row["item_id"]].append(float(value))
    return grouped


def determinism(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Agreement of the repetitions of one question: identical answer text, identical route, and
    the spread of the latency."""
    by_item: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        by_item[row["item_id"]].append(row)
    multi = {k: v for k, v in by_item.items() if len(v) > 1}
    identical = [len({r.get("answer_digest") for r in v}) == 1 for v in multi.values()]
    same_route = [len({tuple(r.get("route") or ()) for r in v}) == 1 for v in multi.values()]
    same_correct = [len({r.get("answer_fact_ok") for r in v}) == 1 for v in multi.values()]
    return {
        "questions_repeated": len(multi),
        "identical_answer_rate": rate_summary(identical),
        "same_route_rate": rate_summary(same_route),
        "same_correctness_rate": rate_summary(same_correct),
    }


def by_category(rows: list[dict[str, Any]]) -> dict[str, Any]:
    cats: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        cats[row["category"]].append(row)
    out = {}
    for name, group in sorted(cats.items()):
        out[name] = {
            "questions": len({r["item_id"] for r in group}),
            "routing_accuracy": rate_summary(per_item(group, "route_ok"))["value"],
            "answer_fact_accuracy": rate_summary(per_item(group, "answer_fact_ok"))["value"],
            "failure_rate": rate_summary(per_item(group, "failed"))["value"],
            "latency_p50_ms": latency_summary([r["latency_ms"] for r in group])["p50"],
        }
    return out


def step_latency(rows: list[dict[str, Any]]) -> dict[str, float]:
    """Mean time per step name per run, over the runs that executed the step."""
    totals: dict[str, list[float]] = defaultdict(list)
    for row in rows:
        for name, ms in (row.get("step_ms") or {}).items():
            totals[name].append(ms)
    return {k: round(fmean(v), 1) for k, v in sorted(totals.items(), key=lambda kv: -fmean(kv[1]))}


def aggregate_cell(rows: list[dict[str, Any]]) -> dict[str, Any]:
    quality = {name: rate_summary(per_item(rows, key)) for name, key in QUALITY.items()}
    quality["slot_extraction_f1"] = slot_f1(rows)
    reliability = {
        "tool_call_validity": pooled_rate(rows, "tool_ok", "tool_calls"),
        "run_failure_rate": rate_summary(per_item(rows, "failed")),
        "router_fallback_rate": rate_summary(per_item(rows, "router_fallback")),
        "retries_per_run": per_run_mean(rows, "retries"),
        "fallbacks_per_run": per_run_mean(rows, "fallbacks"),
        "errors_per_run": per_run_mean(rows, "errors"),
    }
    done = rows
    ttft = [r["ttft_ms"] for r in rows if r.get("ttft_ms")]
    performance = {
        "latency_ms": latency_summary(
            [r["latency_ms"] for r in done],
            per_item(done, "latency_ms"),  # type: ignore[arg-type]
        ),
        "first_event_ms": latency_summary(
            [r["first_event_ms"] for r in rows if r.get("first_event_ms") is not None]
        ),
        "time_to_first_token_ms": latency_summary(ttft) if ttft else None,
        "tokens_in_per_run": per_run_mean(rows, "tokens_in"),
        "tokens_out_per_run": per_run_mean(rows, "tokens_out"),
        "steps_per_run": per_run_mean(rows, "steps"),
        "llm_calls_per_run": per_run_mean(rows, "llm_calls"),
        "step_ms": step_latency(rows),
    }
    return {
        "runs": len(rows),
        "questions": len({r["item_id"] for r in rows}),
        "quality": quality,
        "reliability": reliability,
        "performance": performance,
        "determinism": determinism(rows),
        "by_category": by_category(rows),
    }
