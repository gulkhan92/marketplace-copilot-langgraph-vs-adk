"""Command line: `python -m benchmark run|report|footprint|coldstart`."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Any

from agent_core.bakeoff import GOLDEN, load_golden
from agent_core.config import AgentSettings

from . import coldstart as coldstart_mod
from . import footprint as footprint_mod
from . import report
from .aggregate import aggregate_cell
from .faults import CATEGORIES_FOR_FAULTS, FAULTS
from .runner import (
    FRAMEWORKS,
    LOW_TEMPERATURE,
    BenchConfig,
    PipelineFactory,
    run_cell,
    run_fault,
    summarize_faults,
)
from .store import BENCH_DIR, now, owner_dsn, store_cell, write_json


def log(message: str) -> None:
    print(message, file=sys.stderr, flush=True)


def stub_factory(settings: AgentSettings) -> PipelineFactory:
    """A pipeline over the scripted oracle model. Only the plumbing is exercised."""
    from agent_core.fewshot import FewShotStore
    from agent_core.pipeline import AgentPipeline
    from agent_core.router import IntentRouter
    from agent_core.tools import ToolEnv

    sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "data" / "scripts"))
    from intent_data import INTENTS

    def make(llm: Any) -> AgentPipeline:
        return AgentPipeline(
            llm, ToolEnv(settings=settings), router=IntentRouter(INTENTS), fewshot=FewShotStore([])
        )

    return make


def live_factory(settings: AgentSettings) -> PipelineFactory:
    from agent_core.pipeline import build_default_pipeline

    return lambda llm: build_default_pipeline(settings, llm)


def pick_fault_items(items: list[dict[str, Any]], per_category: int) -> list[dict[str, Any]]:
    chosen: list[dict[str, Any]] = []
    for category in CATEGORIES_FOR_FAULTS:
        chosen += [i for i in items if i["category"] == category and i.get("language") == "en"][
            :per_category
        ]
    return chosen


async def measure(args: argparse.Namespace) -> dict[str, Any]:
    settings = AgentSettings()
    golden_path = Path(args.golden) if args.golden else GOLDEN
    items = load_golden(args.split, golden_path)
    if args.limit:
        items = items[: args.limit]
    if not items:
        raise SystemExit(f"No {args.split} items in {golden_path}. Run `make data-eval` first.")
    if args.stub:
        from agent_core.testing import OracleLLM

        base_llm, factory, kind = OracleLLM(items), stub_factory(settings), "stub"
    else:
        from agent_core.llm import LLMClient

        base_llm, factory, kind = LLMClient(settings), live_factory(settings), "measured"
    config = BenchConfig(
        frameworks=tuple(args.frameworks),
        modes=tuple(args.modes),
        temperatures=tuple(args.temperatures),
        repetitions=args.repetitions,
        split=args.split,
        limit=args.limit,
        thinking=args.thinking,
        persistence=args.persistence,
        kind=kind,
    )
    started = now()
    cells: list[dict[str, Any]] = []
    conn = None
    if not args.no_db:
        try:
            import psycopg

            conn = psycopg.connect(owner_dsn())
        except Exception as exc:  # noqa: BLE001
            log(f"database storage disabled: {type(exc).__name__}")
    for cell in config.cells():
        log(f"cell {cell.label}: {len(items)} questions x {config.repetitions} repetitions")
        cell_started = now()
        rows = await run_cell(
            cell, config, items, base_llm, factory, settings=settings, on_progress=log
        )
        run_config = {"repetitions": config.repetitions, "seed": config.seed, "kind": kind,
                      "persistence": config.persistence, "thinking": config.thinking, "warmup": config.warmup}  # fmt: skip
        if conn is not None:
            store_cell(conn, framework=cell.framework, mode=cell.mode, model=str(base_llm.model),
                       split=args.split, temperature=cell.temperature, config=run_config, rows=rows,
                       started_at=cell_started)  # fmt: skip
        write_json(
            BENCH_DIR / "runs" / f"{cell.label}.json",
            {"cell": cell.label, "config": run_config,
             "runs": [{k: v for k, v in r.items() if k != "trace"} for r in rows]},
        )  # fmt: skip
        cells.append({"framework": cell.framework, "mode": cell.mode, "temperature": cell.temperature,
                      "label": cell.label, "aggregate": aggregate_cell(rows)})  # fmt: skip
    if conn is not None:
        conn.close()
    results: dict[str, Any] = {
        "kind": kind, "model": str(base_llm.model), "split": args.split,
        "questions": len(items), "repetitions": config.repetitions,
        "temperatures": list(config.temperatures), "modes": list(config.modes),
        "persistence": config.persistence, "seed": config.seed, "thinking": config.thinking,
        "started_at": started.isoformat(timespec="seconds"),
        "finished_at": now().isoformat(timespec="seconds"), "cells": cells,
    }  # fmt: skip
    if not args.skip_faults:
        fault_items = pick_fault_items(items, args.fault_items)
        faults: dict[str, Any] = {}
        for framework in config.frameworks:
            faults[framework] = {}
            for fault in FAULTS:
                log(f"fault {fault} on {framework}: {len(fault_items)} questions")
                outcomes = await run_fault(fault, framework, fault_items, base_llm, factory,
                                           persistence=config.persistence, settings=settings)  # fmt: skip
                faults[framework][fault] = summarize_faults(outcomes)
        results["faults"] = faults
    if not args.skip_coldstart:
        log("cold start and memory")
        results["coldstart"] = coldstart_mod.measure()
    write_json(BENCH_DIR / "results.json", results)
    return results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="benchmark", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser(
        "run", help="measure every cell, the faults and the cold start, then report"
    )
    run.add_argument("--split", default="test", choices=["test", "dev"])
    run.add_argument("--golden", help=f"golden set file (default {GOLDEN})")
    run.add_argument(
        "--limit", type=int, default=0, help="use only the first N questions (smoke test)"
    )
    run.add_argument("--frameworks", nargs="+", default=list(FRAMEWORKS), choices=FRAMEWORKS)
    run.add_argument("--modes", nargs="+", default=["A"], choices=["A", "B"])
    run.add_argument("--temperatures", nargs="+", type=float, default=[0.0, LOW_TEMPERATURE])
    run.add_argument("--repetitions", type=int, default=3)
    run.add_argument("--persistence", default="memory", choices=["memory", "postgres"])
    run.add_argument(
        "--thinking",
        type=lambda v: v == "on",
        default=None,
        help="on or off (default: server setting)",
    )
    run.add_argument(
        "--fault-items", type=int, default=3, help="questions per category for the fault suite"
    )
    run.add_argument("--skip-faults", action="store_true")
    run.add_argument("--skip-coldstart", action="store_true")
    run.add_argument("--no-db", action="store_true", help="do not store runs in app.benchmark_*")
    run.add_argument("--no-report", action="store_true")
    run.add_argument(
        "--stub",
        action="store_true",
        help="scripted stand-in model: checks the plumbing, not a measurement",
    )
    sub.add_parser("report", help="regenerate docs/COMPARISON.md and docs/benchmarks/latest.json")
    sub.add_parser("footprint", help="print the engineering footprint as JSON")
    sub.add_parser("coldstart", help="print cold start and memory as JSON")
    args = parser.parse_args(argv)

    if args.command == "run":
        results = asyncio.run(measure(args))
        log(f"done: {len(results['cells'])} cells ({results['kind']})")
        if not args.no_report:
            report.generate()
            log("wrote docs/COMPARISON.md and docs/benchmarks/latest.json")
    elif args.command == "report":
        payload = report.generate()
        log(f"wrote docs/COMPARISON.md and docs/benchmarks/latest.json (kind: {payload['kind']})")
    elif args.command == "footprint":
        print(json.dumps(footprint_mod.measure(), indent=2))
    elif args.command == "coldstart":
        print(json.dumps(coldstart_mod.measure(), indent=2))
    return 0
