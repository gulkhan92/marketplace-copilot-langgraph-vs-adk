"""The bake-off harness, exercised with stand-in models. It checks that scoring and reporting
work, not how good any real model is."""

from __future__ import annotations

import json

import pytest
from _common import connect
from agent_core.bakeoff import (
    contexts_for,
    load_golden,
    probe_tool_calls,
    render_report,
    run_items,
    score_item,
    summarize,
)
from agent_core.fewshot import FewShotStore
from agent_core.llm import LLMResponse, ToolCall
from agent_core.pipeline import AgentPipeline
from agent_core.router import IntentRouter
from agent_core.schemas import RunContext
from agent_core.testing import OracleLLM, ScriptedLLM
from build_eval_sets import Builder
from intent_data import INTENTS

pytestmark = pytest.mark.db


@pytest.fixture(scope="module")
def items(warehouse) -> list[dict]:
    with connect() as conn:
        b = Builder(conn)
        b.fill(6, b.single_metric)
        b.fill(4, b.filtered)
        b.fill(3, b.review_insight)
        b.fill(2, b.forecast)
        b.from_list("ambiguous", ["Show me the trend."], "clarify", 1)
        b.from_list("out_of_scope", ["Recommend a good restaurant near the office."], "refuse", 1)
        out = b.items
    for n, item in enumerate(out, 1):
        item["id"] = f"gq-{n:03d}"
        item["split"] = "dev"
    return out


def pipeline_for(env, llm) -> AgentPipeline:
    return AgentPipeline(llm, env, router=IntentRouter(INTENTS), fewshot=FewShotStore([]))


def test_oracle_scores_perfectly_and_a_broken_model_scores_low(env, items, enrichment) -> None:
    good = summarize(run_items(pipeline_for(env, OracleLLM(items)), items))
    assert good["route_accuracy"] == 1.0 and good["value_accuracy"] == 1.0
    assert good["plan_valid_first_try"] == 1.0 and good["verified_rate"] == 1.0
    bad_llm = ScriptedLLM(lambda m, k: "I do not know.")
    bad = summarize(run_items(pipeline_for(env, bad_llm), items))
    assert bad["plan_valid_first_try"] == 0.0 and bad["router_fallback_rate"] == 1.0
    assert bad["route_accuracy"] < good["route_accuracy"]
    assert bad["retries_per_item"] >= 2.0 and good["retries_per_item"] == 0.0


def test_score_item_flags_wrong_values(env, items) -> None:
    item = next(i for i in items if i["category"] == "single_metric")
    oracle = OracleLLM(items)
    result = pipeline_for(env, oracle).run(item["question"], RunContext(role="analyst"))
    assert score_item(item, result).value_ok
    tampered = {
        **item,
        "expected_facts": [{"name": "x", "value": 123456789.0, "tolerance_rel": 0.01}],
    }
    assert score_item(tampered, result).value_ok is False


def test_tool_call_probe_counts_valid_calls(env, items) -> None:
    def handler(messages, kwargs):
        tools = {t["function"]["name"] for t in kwargs["tools"]}
        if "run_metric_query" in tools:
            call = ToolCall("run_metric_query", json.dumps({"spec": {"metrics": ["gmv"]}}))
        elif "search_reviews" in tools:
            call = ToolCall("search_reviews", json.dumps({"query": "entrega atraso"}))
        else:
            call = ToolCall("forecast_revenue", json.dumps({"metric": "gmv", "horizon_months": 2}))
        return LLMResponse(text="", tool_calls=[call], tokens_in=10, tokens_out=10, latency_ms=1.0)

    probe = probe_tool_calls(ScriptedLLM(handler), pipeline_for(env, OracleLLM(items)), items)
    assert probe.attempted >= 8 and probe.attempted == probe.called == probe.right_tool
    assert probe.valid_args == probe.attempted and probe.executed == probe.attempted, probe.details


def test_tool_call_probe_reports_invalid_calls(env, items) -> None:
    replies = iter(
        [LLMResponse(text="I will answer in prose")]
        + [
            LLMResponse(
                text="", tool_calls=[ToolCall("run_metric_query", '{"spec": {"metrics": []}}')]
            )
        ]
        * 20
        + [LLMResponse(text="", tool_calls=[ToolCall("drop_database", "{}")])] * 20
    )
    probe = probe_tool_calls(
        ScriptedLLM(lambda m, k: next(replies)), pipeline_for(env, OracleLLM(items)), items, limit=6
    )
    assert probe.called < probe.attempted + 1 and probe.executed == 0 and probe.details


def test_contexts_follow_the_item_role(items) -> None:
    assert contexts_for({"role": "analyst"}).role == "analyst"
    assert contexts_for({"role": "seller", "seller_id": "s1"}).seller_id == "s1"


def test_golden_loader_filters_by_split(tmp_path) -> None:
    path = tmp_path / "golden.jsonl"
    path.write_text(
        "\n".join(
            json.dumps(r) for r in ({"id": "a", "split": "dev"}, {"id": "b", "split": "test"})
        ),
        encoding="utf-8",
    )
    assert [r["id"] for r in load_golden("dev", path)] == ["a"]


def test_report_lists_every_candidate(env, items) -> None:
    summary = summarize(run_items(pipeline_for(env, OracleLLM(items)), items))
    rows = [
        {
            "label": name,
            "thinking": thinking,
            "summary": summary,
            "throughput": {"tokens_per_second": 50.0, "ttft_ms": 100},
            "probe": {"attempted": 5, "executed": 5},
            "memory_mb": None,
        }
        for name in ("qwen", "granite")
        for thinking in (False, True)
    ]
    report = render_report(
        rows, {"split": "dev", "items": len(items), "seed": 7, "date": "2026-12-10"}
    )
    assert report.count("| qwen |") == 2 and report.count("| granite |") == 2 and "5/5" in report
