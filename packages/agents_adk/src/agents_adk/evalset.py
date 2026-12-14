"""Builds an ADK evalset from the golden set, for `adk eval` and `adk web`.

Each golden question becomes an eval case with the tool calls a correct run makes (analytics
questions call run_metric_query with the expected spec, review questions call the three review
tools, forecasts call forecast_revenue, refusals and clarifications call no tool). ADK's tool
trajectory metric scores a run against them. The numeric answer checks, the routing, the guards and
the confidence intervals stay with the shared benchmark harness, because ADK's built-in metrics
compare text and tool names, not tolerances on numbers."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from agent_core.config import REPO_ROOT
from google.adk.evaluation.eval_case import EvalCase, IntermediateData, Invocation, SessionInput
from google.adk.evaluation.eval_set import EvalSet
from google.genai import types

APP_NAME = "marketplace_copilot"
DEFAULT_OUT = REPO_ROOT / "docs" / "benchmarks" / "adk.evalset.json"


def expected_tool_uses(item: dict[str, Any]) -> list[types.FunctionCall]:
    route = item["expected_route"]
    calls: list[types.FunctionCall] = []
    if "analytics" in route:
        specs = item.get("expected_spec")
        specs = specs if isinstance(specs, list) else [specs] if specs else []
        calls += [types.FunctionCall(name="run_metric_query", args={"spec": s}) for s in specs]
    if "reviews" in route:
        calls += [
            types.FunctionCall(name="get_review_stats", args={}),
            types.FunctionCall(name="search_reviews", args={}),
            types.FunctionCall(name="get_review_topics", args={}),
        ]
    if "forecast" in route:
        calls.append(
            types.FunctionCall(name="forecast_revenue", args=item.get("expected_slots") or {})
        )
    return calls


def build_evalset(items: list[dict[str, Any]], name: str = "marketplace_copilot_dev") -> EvalSet:
    cases = []
    for item in items:
        cases.append(
            EvalCase(
                eval_id=item["id"],
                conversation=[
                    Invocation(
                        invocation_id=f"{item['id']}-1",
                        user_content=types.Content(
                            role="user", parts=[types.Part(text=item["question"])]
                        ),
                        intermediate_data=IntermediateData(tool_uses=expected_tool_uses(item)),
                    )
                ],
                session_input=SessionInput(app_name=APP_NAME, user_id="adk-tools", state={}),
            )
        )
    return EvalSet(
        eval_set_id=name,
        name=name,
        description="Golden questions of the dev split with the expected tool calls.",
        eval_cases=cases,
    )


def main(argv: list[str] | None = None) -> int:
    from agent_core.bakeoff import load_golden

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", default="dev", choices=["dev"])
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args(argv)
    evalset = build_evalset(load_golden(args.split))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        json.dumps(evalset.model_dump(mode="json", exclude_none=True), indent=2) + "\n"
    )
    print(f"wrote {len(evalset.eval_cases)} eval cases to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
