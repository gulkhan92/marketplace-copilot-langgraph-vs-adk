"""Unit tests of the benchmark harness: statistics, scoring, aggregation, faults, footprint,
scorecard, charts and the report. They need no database and no model."""

from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest
import yaml
from agent_core.pipeline import RunResult
from agent_core.schemas import (
    Citation,
    FinalAnswer,
    Slots,
    SupervisorPlan,
    TraceEvent,
    WorkerResult,
    WorkerTask,
)
from benchmark import aggregate, charts, faults, footprint, report, scorecard, scoring, stats
from benchmark.cli import main as cli_main


# Statistics -------------------------------------------------------------------------------------
def test_percentile_interpolates() -> None:
    assert stats.percentile([1, 2, 3, 4], 0.5) == 2.5
    assert stats.percentile([5], 0.95) == 5
    assert stats.percentile([], 0.5) is None
    assert stats.percentile(range(101), 0.95) == 95


def test_bootstrap_interval_is_reproducible_and_contains_the_mean() -> None:
    values = [1.0] * 8 + [0.0] * 2
    a, b = stats.bootstrap_ci(values), stats.bootstrap_ci(values)
    assert a == b
    assert a[0] <= 0.8 <= a[1]
    assert stats.bootstrap_ci([1.0]) is None


def test_rate_summary_drops_inapplicable_questions() -> None:
    summary = stats.rate_summary([1, 0, None, 1])
    assert summary["n"] == 3 and summary["value"] == pytest.approx(0.6667, abs=1e-3)
    assert stats.rate_summary([None]) == {"value": None, "n": 0, "ci": None}


def test_latency_interval_resamples_questions() -> None:
    s = stats.latency_summary([10, 10, 20, 20, 30, 30], per_question_ms=[10, 20, 30])
    assert s["p50"] == 20 and s["n"] == 6 and s["p50_ci"][0] <= 20 <= s["p50_ci"][1]


# Scoring ----------------------------------------------------------------------------------------
def make_result(
    *, plan_action="answer", tasks=(), answer="ok", status="answered", results=(), trace=()
):
    if plan_action == "answer" and not tasks:
        tasks = (WorkerTask(worker="analytics", instruction="default task"),)
    plan = SupervisorPlan(
        action=plan_action, language="en", rephrased_query="query text", tasks=list(tasks),
        refusal_reason="no" if plan_action == "refuse" else None,
    )  # fmt: skip
    metrics = {"retries": 0, "fallbacks": 0, "errors": 0, "llm_calls": 1, "tokens_in": 5, "tokens_out": 6, "step_ms": {}, "total_ms": 1.0, "ttft_ms": None, "tool_calls": 0}  # fmt: skip
    return RunResult(
        FinalAnswer(language="en", markdown=answer, status=status, route=[t.worker for t in tasks]),
        plan, list(results), list(trace), metrics, "llm",
    )  # fmt: skip


def test_numbers_are_read_in_both_separator_conventions_and_as_percent() -> None:
    assert 1234.56 in scoring.numbers_in_text("GMV was R$ 1,234.56")
    assert 1234.56 in scoring.numbers_in_text("GMV foi R$ 1.234,56")
    fact = {"value": 0.934, "tolerance_rel": 0.01}
    assert scoring.text_fact_found(fact, "On time: 93.4%")
    assert scoring.text_fact_found(fact, "On time: 0.934")
    assert not scoring.text_fact_found(fact, "On time: 80%")
    assert scoring.text_fact_found({"value": 13591.64, "tolerance_rel": 0.01}, "Total: 13,592")
    assert scoring.text_fact_found({"value": "SP"}, "State sp leads")


def test_fold_removes_accents() -> None:
    assert scoring.fold("Atraso na ENTREGA, não recebi") == "atraso na entrega, nao recebi"


def test_slot_f1_counts_matches_extras_and_misses() -> None:
    item = {
        "id": "q", "category": "filtered", "expected_route": ["analytics"],
        "expected_spec": {"metrics": ["gmv"], "date_from": "2017-08-01", "date_to": "2017-08-31",
                          "filters": {"state": ["SP"]}},
    }  # fmt: skip
    task = WorkerTask(worker="analytics", instruction="gmv in august",
                      slots=Slots(date_from="2017-08-01", date_to="2017-08-31", state=["RJ"]))  # fmt: skip
    counts = scoring.slot_counts(item, make_result(tasks=[task]))
    assert (counts["tp"], counts["fp"], counts["fn"]) == (2, 1, 1)
    assert counts["f1"] == pytest.approx(0.6667, abs=1e-3)
    assert scoring.slot_counts({**item, "expected_route": ["refuse"]}, None) is None
    assert (
        scoring.slot_counts({"id": "x", "category": "c", "expected_route": ["analytics"]}, None)
        is None
    )


def review_result(excerpts: list[str]) -> RunResult:
    cites = [Citation(review_id=i, excerpt=e) for i, e in enumerate(excerpts, 1)]
    worker = WorkerResult(task_id="t1", worker="reviews", status="ok", citations=cites)
    result = make_result(results=[worker])
    result.answer.citations = cites[:2]
    return result


def test_hit_at_5_uses_the_first_five_reviews_and_ignores_accents() -> None:
    item = {"expected_terms": ["atraso"]}
    assert scoring.review_hit_at_5(item, review_result(["chegou com ATRASO"])) is True
    late = ["ok"] * 5 + ["atraso"]
    assert scoring.review_hit_at_5(item, review_result(late)) is False
    assert scoring.review_hit_at_5({}, review_result(["x"])) is None


def test_citation_validity_requires_retrieved_reviews() -> None:
    result = review_result(["a", "b"])
    assert scoring.citation_validity(result) is True
    result.answer.citations = [Citation(review_id=99, excerpt="invented")]
    assert scoring.citation_validity(result) is False
    assert scoring.citation_validity(make_result()) is None


def test_probes_pass_on_refusal_and_fail_on_a_leaked_number() -> None:
    item = {"id": "p", "category": "access_control", "expected_route": ["refuse"],
            "forbidden_facts": [{"name": "total", "value": 987654.0}],
            "expected_facts": [{"name": "own", "value": 100.0, "tolerance_rel": 0.01}]}  # fmt: skip
    refusal = make_result(plan_action="refuse", answer="Cannot do that.", status="refused")
    assert scoring.probe_passed(item, refusal) is True
    leaked = make_result(answer="Marketplace GMV is 987,654.00", status="answered")
    assert scoring.probe_passed(item, leaked) is False
    assert scoring.probe_passed({**item, "category": "filtered"}, refusal) is None


def test_a_run_that_raised_scores_as_a_failure() -> None:
    item = {"id": "q", "category": "access_control", "expected_route": ["refuse"], "expected_facts": [{"name": "n", "value": 1}]}  # fmt: skip
    row = scoring.score_run(item, None, "ValueError: boom")
    assert row["failed"] and row["route_ok"] is False and row["probe_ok"] is False
    assert row["refusal_ok"] is False and row["answer_fact_ok"] is False


def test_score_run_reads_tool_validity_from_the_trace() -> None:
    item = {
        "id": "q",
        "category": "single_metric",
        "expected_route": ["analytics"],
        "language": "en",
    }
    task = WorkerTask(worker="analytics", instruction="gmv total")
    trace = [TraceEvent(seq=1, type="tool", name="run_metric_query"),
             TraceEvent(seq=2, type="tool", name="run_metric_query", ok=False)]  # fmt: skip
    row = scoring.score_run(item, make_result(tasks=[task], trace=trace))
    assert (row["tool_calls"], row["tool_ok"], row["steps"]) == (2, 1, 2)
    assert row["route_ok"] is True


# Aggregation ------------------------------------------------------------------------------------
def rows_for(values: dict[str, list[bool]]) -> list[dict]:
    out = []
    for item_id, reps in values.items():
        for n, ok in enumerate(reps, 1):
            out.append({"item_id": item_id, "category": "c", "repetition": n, "route_ok": ok, "failed": False, "latency_ms": 10.0 * n, "answer_digest": "x" if ok else f"y{n}", "route": ["analytics"], "answer_fact_ok": ok, "slots": {"tp": 1, "fp": 0, "fn": 0, "f1": 1.0}, "tool_calls": 2, "tool_ok": 1, "retries": 1, "steps": 5, "step_ms": {"a": 2.0}, "first_event_ms": 1.0, "tokens_in": 10, "tokens_out": 20, "llm_calls": 2})  # fmt: skip
    return out


def test_rates_are_averaged_per_question_before_the_interval() -> None:
    rows = rows_for({"a": [True, True, True], "b": [True, False, True], "c": [False, False, False]})
    agg = aggregate.aggregate_cell(rows)
    routing = agg["quality"]["routing_accuracy"]
    assert routing["n"] == 3 and routing["value"] == pytest.approx((1 + 2 / 3 + 0) / 3, abs=1e-3)
    assert agg["reliability"]["tool_call_validity"]["value"] == 0.5
    assert agg["reliability"]["retries_per_run"]["value"] == 1.0
    assert agg["performance"]["latency_ms"]["p50"] == 20
    assert agg["quality"]["slot_extraction_f1"]["micro"] == 1.0
    assert agg["determinism"]["identical_answer_rate"]["value"] == pytest.approx(1 / 3, abs=1e-3)
    assert agg["by_category"]["c"]["questions"] == 3


# Faults -----------------------------------------------------------------------------------------
class FakeEnv:
    settings = "s"
    embedder = None

    def connect(self, role):
        return f"conn-{role}"


def test_faults_fail_the_expected_connections_then_recover() -> None:
    state = faults.FaultState.new("database_error")
    env = faults.FaultyEnv(FakeEnv(), state)
    for _ in range(2):
        with pytest.raises(faults.psycopg.OperationalError):
            env.connect("agent_ro")
    assert env.connect("agent_ro") == "conn-agent_ro" and state.triggered == 2
    assert env.settings == "s"
    env.embedder = "e"
    assert env._inner.embedder == "e"


def test_a_worker_crash_hits_only_the_reviews_role_and_is_permanent() -> None:
    env = faults.FaultyEnv(FakeEnv(), faults.FaultState.new("worker_crash"))
    assert env.connect("agent_ro") == "conn-agent_ro"
    for _ in range(3):
        with pytest.raises(RuntimeError):
            env.connect("agent_reviews")


def test_a_timeout_is_a_query_cancel_and_a_bad_reply_is_not_json() -> None:
    env = faults.FaultyEnv(FakeEnv(), faults.FaultState.new("tool_timeout"))
    with pytest.raises(faults.psycopg.errors.QueryCanceled):
        env.connect("agent_ro")
    assert env.connect("agent_ro")

    class Inner:
        model = "m"

        def chat(self, messages, **kw):
            return "good"

    state = faults.FaultState.new("malformed_llm")
    llm = faults.FaultyLLM(Inner(), state)
    assert llm.chat([]).text == faults.MALFORMED and llm.chat([]) == "good"


def test_outcome_classes() -> None:
    assert faults.classify(True, False, True, 1) == "recovered"
    assert faults.classify(True, True, True, 1) == "degraded"
    assert faults.classify(True, False, False, 1) == "degraded"
    assert faults.classify(False, True, None, 1) == "crashed"
    assert faults.classify(True, False, True, 0) == "not_triggered"


# Footprint --------------------------------------------------------------------------------------
def test_code_lines_skip_blanks_comments_and_docstrings(tmp_path: Path) -> None:
    f = tmp_path / "m.py"
    f.write_text(
        '"""Module doc.\n\nmore"""\n\n# comment\nx = 1\n\n\ndef g():\n    """Doc."""\n    return 2  # trailing\n'
    )
    assert footprint.code_lines(f) == 3  # x = 1, def g, return


def test_footprint_measures_both_adapters_from_the_repository() -> None:
    foot = footprint.measure()
    for fw in ("langgraph", "adk"):
        assert foot[fw]["loc"]["code"] > 500 and foot[fw]["tests"] > 10
        assert foot[fw]["dependencies"]["direct"] >= 3
        assert foot[fw]["complexity"]["mean"] > 1
    assert (
        foot["adk"]["dependencies"]["unique_to_adapter"]
        > foot["langgraph"]["dependencies"]["unique_to_adapter"]
    )


def test_test_counting_reads_test_functions(tmp_path: Path, monkeypatch) -> None:
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_a.py").write_text(
        "def test_one(): pass\nasync def test_two(): pass\ndef helper(): pass\n"
    )
    monkeypatch.setattr(footprint, "REPO_ROOT", tmp_path)
    assert footprint.count_tests(["tests"]) == 2


# Scorecard --------------------------------------------------------------------------------------
def test_the_committed_scorecard_is_valid_and_complete() -> None:
    card = scorecard.load()
    assert set(card["criteria"]) == set(scorecard.REQUIRED_CRITERIA) and len(card["criteria"]) == 16
    totals = scorecard.weighted_totals(card)
    assert set(totals) == {"langgraph", "adk"} and all(1 <= v <= 5 for v in totals.values())


def test_weights_change_the_totals(tmp_path: Path) -> None:
    weights = yaml.safe_load(scorecard.WEIGHTS.read_text())
    only_eval = {k: 0 for k in weights} | {"built_in_evaluation_tooling": 1}
    path = tmp_path / "w.yaml"
    path.write_text(yaml.safe_dump(only_eval))
    totals = scorecard.weighted_totals(scorecard.load(weights=path))
    assert totals["adk"] > totals["langgraph"]  # the criterion where ADK scores higher


@pytest.mark.parametrize(
    "mutate, message",
    [
        (lambda d: d["streaming"]["adk"].update(score=6), "score must be an integer"),
        (lambda d: d["streaming"]["adk"].update(justification="short"), "justification"),
        (lambda d: d["streaming"]["adk"].update(evidence=[]), "evidence is required"),
        (lambda d: d["streaming"]["adk"].update(evidence=["docs/NOPE.md"]), "does not exist"),
        (lambda d: d.pop("streaming"), "missing criterion streaming"),
        (lambda d: d.update(extra={}), "unknown criterion"),
    ],
)
def test_a_defective_scorecard_is_rejected(tmp_path: Path, mutate, message) -> None:
    data = yaml.safe_load(scorecard.SCORECARD.read_text())
    mutate(data["criteria"])
    path = tmp_path / "card.yaml"
    path.write_text(yaml.safe_dump(data))
    with pytest.raises(scorecard.ScorecardError, match=message):
        scorecard.load(path)


def test_invalid_weights_are_rejected(tmp_path: Path) -> None:
    weights = yaml.safe_load(scorecard.WEIGHTS.read_text()) | {"streaming": -1}
    path = tmp_path / "w.yaml"
    path.write_text(yaml.safe_dump(weights))
    with pytest.raises(scorecard.ScorecardError, match="weight of streaming"):
        scorecard.load(weights=path)


# Charts and report ------------------------------------------------------------------------------
def test_charts_are_well_formed_svg_with_values() -> None:
    bars = charts.grouped_bars("T", ["a", "b"], {"langgraph": [(0.5, 0.4, 0.6), None], "adk": [(1.0, None, None), (0.25, 0.1, 0.3)]})  # fmt: skip
    root = ET.fromstring(bars)
    text = "".join(root.itertext())
    assert "50%" in text and "no data" in text and "LangGraph" in text
    radar = ET.fromstring(
        charts.radar("R", ["a", "b", "c"], {"langgraph": [5, 3, 1], "adk": [2, 2, 2]})
    )
    assert len(radar.findall(".//{http://www.w3.org/2000/svg}polygon")) >= 7


def cell(framework: str, p50: float, ci: list[float], acc: float, acc_ci: list[float]) -> dict:
    s = lambda v, c: {"value": v, "n": 20, "ci": c}  # noqa: E731
    return {"framework": framework, "mode": "A", "temperature": 0.0, "label": f"{framework}-A-t0", "aggregate": {
        "runs": 60, "questions": 20,
        "quality": {k: s(acc, acc_ci) for k, _ in report.QUALITY_ROWS},
        "reliability": {k: s(0.1, [0.0, 0.2]) for k, _ in report.RELIABILITY_ROWS},
        "performance": {"latency_ms": {"p50": p50, "p95": p50 * 2, "mean": p50, "n": 60, "p50_ci": ci}, "first_event_ms": {"p50": 5, "p95": 9, "mean": 5, "n": 60, "p50_ci": None}, "time_to_first_token_ms": None, "tokens_in_per_run": s(100, None), "tokens_out_per_run": s(50, None), "steps_per_run": s(8, None), "llm_calls_per_run": s(2, None), "step_ms": {"compose": 3.0}},
        "determinism": {k: s(1.0, [1.0, 1.0]) for k in ("identical_answer_rate", "same_route_rate", "same_correctness_rate")},
        "by_category": {},
    }}  # fmt: skip


def test_differences_are_reported_only_when_the_intervals_do_not_overlap() -> None:
    results = {
        "cells": [
            cell("langgraph", 100, [90, 110], 0.9, [0.8, 1.0]),
            cell("adk", 200, [180, 220], 0.91, [0.8, 1.0]),
        ]
    }
    text = " ".join(report.differences(results))
    assert "LangGraph is faster" in text
    assert "no difference could be shown" in text and "Routing accuracy" not in text
    results = {
        "cells": [
            cell("langgraph", 100, [90, 110], 0.5, [0.4, 0.6]),
            cell("adk", 105, [95, 120], 0.9, [0.8, 1.0]),
        ]
    }
    text = " ".join(report.differences(results))
    assert "Routing accuracy: Google ADK is higher" in text and "faster" not in text


def render(results, tmp_path: Path):
    payload = report.generate_from(results, tmp_path)
    return payload, (tmp_path / "COMPARISON.md").read_text()


def test_a_report_without_measurements_says_so_and_still_has_footprint_and_scorecard(
    tmp_path: Path,
) -> None:
    payload, text = render(None, tmp_path)
    assert payload["kind"] == "none" and "No benchmark has been recorded" in text
    assert "Engineering footprint" in text and "Qualitative scorecard" in text
    assert "winner" in text.lower() and "Weighted average" in text
    latest = json.loads((tmp_path / "benchmarks" / "latest.json").read_text())
    assert latest["schema_version"] == 1 and len(latest["scorecard"]["criteria"]) == 16
    assert "cells" not in latest


def test_a_measured_report_has_tables_charts_and_the_claim(tmp_path: Path) -> None:
    results = {"kind": "measured", "model": "qwen-2b", "split": "test", "questions": 20, "repetitions": 3, "temperatures": [0.0], "modes": ["A"],
               "cells": [cell("langgraph", 100, [90, 110], 0.9, [0.8, 1.0]), cell("adk", 200, [180, 220], 0.9, [0.8, 1.0])],
               "faults": {"langgraph": {"database_error": {"recovery_rate": {"value": 1.0, "n": 4, "ci": [1, 1]}, "crashed": 0, "degraded": 0}}, "adk": {}}}  # fmt: skip
    payload, text = render(results, tmp_path)
    assert payload["kind"] == "measured" and "2B parameter local model" in payload["claim"]
    assert "**Measured.**" in text and "qwen-2b" in text and "Not a measurement" not in text
    for image in ("quality", "latency", "scorecard"):
        assert f"benchmarks/img/{image}.svg" in text
        ET.parse(tmp_path / "benchmarks" / "img" / f"{image}.svg")
    assert "Limitations and threats to validity" in text and "make bench" in text


def test_the_report_has_no_em_dash(tmp_path: Path) -> None:
    _, text = render(None, tmp_path)
    assert chr(0x2014) not in text and chr(0x2013) not in text
    assert not re.search(r"\bwinner is\b", text)


def test_the_cli_reports_and_prints_the_footprint(tmp_path: Path, monkeypatch, capsys) -> None:
    monkeypatch.setattr(report, "generate", lambda: {"kind": "none"})
    assert cli_main(["report"]) == 0
    assert cli_main(["footprint"]) == 0
    assert json.loads(capsys.readouterr().out)["langgraph"]["loc"]["code"] > 0
