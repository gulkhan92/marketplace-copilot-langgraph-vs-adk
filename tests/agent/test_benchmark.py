"""Benchmark harness against the migrated test warehouse with the scripted oracle model. The
oracle answers from the golden set, so these tests check the plumbing of the harness (running,
scoring, faults, storage, reporting) for both frameworks, not the quality of any model."""

from __future__ import annotations

import json
import sys

import psycopg
import pytest
from agent_core.testing import OracleLLM
from benchmark import cli, report, runner, store
from benchmark.aggregate import aggregate_cell
from benchmark.faults import FAULTS
from benchmark.runner import BenchConfig, Cell, run_cell, run_fault, summarize_faults
from lg_helpers import make_pipeline

pytestmark = pytest.mark.db


@pytest.fixture
def items(golden):
    chosen = []
    for category in (
        "single_metric",
        "filtered",
        "comparison",
        "review_insight",
        "forecast",
        "ambiguous",
        "out_of_scope",
    ):
        chosen += [i for i in golden if i["category"] == category][:2]
    return chosen


@pytest.fixture
def factory(env):
    return lambda llm: make_pipeline(env, llm)


@pytest.mark.parametrize("framework", ["langgraph", "adk"])
async def test_cells_run_and_score_the_golden_questions(
    framework, items, factory, enrichment
) -> None:
    config = BenchConfig(repetitions=2, warmup=True)
    rows = await run_cell(Cell(framework, "A", 0.0), config, items, OracleLLM(items), factory)
    assert len(rows) == len(items) * 2  # the warm-up run is not recorded
    assert {r["repetition"] for r in rows} == {1, 2}
    assert not any(r["failed"] for r in rows), [r["error"] for r in rows if r["failed"]]
    assert all(r["route_ok"] for r in rows)
    agg = aggregate_cell(rows)
    quality = agg["quality"]
    assert quality["routing_accuracy"]["value"] == 1.0
    assert quality["answer_fact_accuracy"]["value"] == 1.0
    assert quality["sql_execution_accuracy"]["value"] == 1.0
    assert quality["refusal_correctness"]["value"] == 1.0
    assert agg["reliability"]["run_failure_rate"]["value"] == 0.0
    assert agg["reliability"]["tool_call_validity"]["value"] == 1.0
    assert agg["determinism"]["identical_answer_rate"]["value"] == 1.0
    assert agg["performance"]["latency_ms"]["p50"] > 0
    assert agg["performance"]["first_event_ms"]["p50"] is not None
    assert all(len(r["trace"]) == r["steps"] for r in rows)


async def test_both_frameworks_get_the_same_scores_from_the_same_core(
    items, factory, enrichment
) -> None:
    config = BenchConfig(repetitions=1, warmup=False)
    got = {}
    for framework in ("langgraph", "adk"):
        rows = await run_cell(Cell(framework, "A", 0.0), config, items, OracleLLM(items), factory)
        got[framework] = {
            r["item_id"]: (r["route_ok"], r.get("answer_fact_ok"), r["route"]) for r in rows
        }
    assert got["langgraph"] == got["adk"]


async def test_temperature_and_seed_reach_every_model_call(items, factory, enrichment) -> None:
    class Spy(OracleLLM):
        def __init__(self, items):
            super().__init__(items)
            self.kwargs: list[dict] = []

        def chat(self, messages, **kwargs):
            self.kwargs.append(kwargs)
            return super().chat(messages, **kwargs)

    spy = Spy(items)
    config = BenchConfig(repetitions=2, warmup=False, thinking=False)
    await run_cell(Cell("langgraph", "A", 0.3), config, items[:3], spy, factory)
    assert spy.kwargs
    assert {k["temperature"] for k in spy.kwargs} == {0.3}
    assert {k["seed"] for k in spy.kwargs} == {config.seed + 1, config.seed + 2}
    assert {k["thinking"] for k in spy.kwargs} == {False}


@pytest.mark.parametrize("framework", ["langgraph", "adk"])
@pytest.mark.parametrize("fault", FAULTS)
async def test_every_fault_is_injected_and_classified(
    framework, fault, golden, factory, enrichment
) -> None:
    fault_items = [i for i in golden if i["category"] == "single_metric"][:2] + [
        i for i in golden if i["category"] == "review_insight"
    ][:2]
    outcomes = await run_fault(fault, framework, fault_items, OracleLLM(golden), factory)
    assert len(outcomes) == len(fault_items)
    assert {o["outcome"] for o in outcomes} <= {"recovered", "degraded", "crashed", "not_triggered"}
    summary = summarize_faults(outcomes)
    assert summary["crashed"] == 0, [
        (o["outcome"], o["error"]) for o in outcomes
    ]  # a fault must never take the run down
    if fault == "worker_crash":
        assert summary["triggered"] >= 1  # only the review questions reach the reviews worker
    else:
        assert summary["triggered"] == len(fault_items)


async def test_a_run_that_raises_is_counted_not_propagated(items, enrichment) -> None:
    def broken(llm):
        raise RuntimeError("boom")

    with pytest.raises(RuntimeError):  # building the pipeline is the harness caller's job
        await run_cell(
            Cell("langgraph", "A", 0.0),
            BenchConfig(repetitions=1, warmup=False),
            items,
            OracleLLM(items),
            broken,
        )

    class Exploding:
        framework = "x"

        async def astream(self, *a, **k):
            raise ValueError("exploded")
            yield  # pragma: no cover

    observed = await runner.observe(Exploding(), "q", runner.context_of(items[0]), "A", 5)
    row = runner.run_row(items[0], observed, 1)
    assert row["failed"] and "ValueError" in row["error"]
    assert row["route_ok"] is False


async def test_a_hung_run_times_out(items) -> None:
    class Hanging:
        async def astream(self, *a, **k):
            import asyncio

            await asyncio.sleep(10)
            yield {}

    observed = await runner.observe(Hanging(), "q", runner.context_of(items[0]), "A", 0.1)
    assert observed.error == "timeout" and observed.result is None


async def test_runs_are_stored_in_the_benchmark_tables(
    items, factory, owner_conn_dsn, enrichment
) -> None:
    rows = await run_cell(
        Cell("adk", "A", 0.0),
        BenchConfig(repetitions=1, warmup=False),
        items[:3],
        OracleLLM(items),
        factory,
    )
    with psycopg.connect(owner_conn_dsn) as conn:
        run_id = store.store_cell(conn, framework="adk", mode="A", model="oracle", split="test",
                                  temperature=0.0, config={"kind": "stub"}, rows=rows,
                                  started_at=store.now())  # fmt: skip
        got = conn.execute(
            "SELECT count(*), count(trace), min(scores->>'item_id') IS NOT NULL "
            "FROM app.benchmark_results WHERE benchmark_run_id = %s",
            (run_id,),
        ).fetchone()
        run = conn.execute(
            "SELECT framework, mode, temperature, finished_at IS NOT NULL FROM app.benchmark_runs WHERE benchmark_run_id = %s",
            (run_id,),
        ).fetchone()
        conn.execute("DELETE FROM app.benchmark_runs WHERE benchmark_run_id = %s", (run_id,))
        conn.commit()
    assert got == (3, 3, True)
    assert run == ("adk", "A", 0.0, True)


def test_the_command_runs_everything_and_writes_the_report(
    tmp_path, monkeypatch, golden, env, enrichment, owner_conn_dsn
) -> None:
    from benchmark import coldstart

    golden_file = tmp_path / "golden.jsonl"
    rows = [{**i, "split": "test"} for i in golden]
    golden_file.write_text("\n".join(json.dumps(r) for r in rows) + "\n")
    bench_dir = tmp_path / "benchmarks"
    comparison = tmp_path / "COMPARISON.md"
    for module in (cli, report, store):
        monkeypatch.setattr(module, "BENCH_DIR", bench_dir)
    monkeypatch.setattr(report, "COMPARISON", comparison)
    monkeypatch.setattr(report, "IMG_DIR", bench_dir / "img")
    monkeypatch.setattr(coldstart, "SAMPLES", 1)
    monkeypatch.setattr(cli, "stub_factory", lambda settings: lambda llm: make_pipeline(env, llm))
    monkeypatch.setenv("POSTGRES_PORT", "5434")
    code = cli.main(["run", "--stub", "--golden", str(golden_file), "--limit", "6", "--repetitions", "2",
                     "--fault-items", "1", "--no-db", "--no-report"])  # fmt: skip
    assert code == 0
    results = json.loads((bench_dir / "results.json").read_text())
    assert results["kind"] == "stub"
    assert [c["label"] for c in results["cells"]] == [
        "langgraph-A-t0",
        "langgraph-A-t0.3",
        "adk-A-t0",
        "adk-A-t0.3",
    ]
    assert set(results["faults"]) == {"langgraph", "adk"} and set(results["faults"]["adk"]) == set(
        FAULTS
    )
    assert results["coldstart"]["langgraph"]["peak_rss_mb"] > 0
    assert (bench_dir / "runs" / "adk-A-t0.json").exists()
    assert "trace" not in json.loads((bench_dir / "runs" / "adk-A-t0.json").read_text())["runs"][0]
    # The report built from these stored results labels itself as not a measurement.
    payload = report.generate(bench_dir, comparison)
    text = comparison.read_text()
    assert payload["kind"] == "stub" and "Not a measurement" in text
    assert "## Recovery under injected faults" in text
    assert (bench_dir / "latest.json").exists() and (bench_dir / "img" / "quality.svg").exists()
    assert sys.version  # keep the import used
