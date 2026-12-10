"""Model bake-off harness. Runs the dev split of the golden set through the reference pipeline
for each candidate model and scores supervisor plans, metric specs, tool calls and the composed
answer with deterministic checks, plus throughput and memory.

Usage:
    python -m agent_core.bakeoff --split dev --candidate "qwen=mlx-community/Qwen3.5-2B-OptiQ-4bit" ...

The model server is started per candidate when --launch is given, otherwise the server at
LLM_BASE_URL must already serve the candidate. Only the dev split is used for tuning.
"""

from __future__ import annotations

import argparse
import json
import statistics
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from .config import REPO_ROOT, AgentSettings
from .llm import ChatModel, LLMClient, LLMError
from .pipeline import AgentPipeline, PipelineConfig, RunResult
from .schemas import RunContext
from .toolspecs import ARG_MODELS, openai_tools

GOLDEN = REPO_ROOT / "data" / "eval" / "golden_questions.jsonl"
THROUGHPUT_PROMPT = (
    "Write a numbered list of twelve short tips for analysing the delivery performance of an "
    "online marketplace. One sentence per tip."
)


@dataclass
class ItemOutcome:
    item_id: str
    category: str
    route_ok: bool
    refused_ok: bool | None
    plan_first_try: bool
    plan_source: str
    spec_valid: bool | None
    value_ok: bool | None
    citations_ok: bool | None
    indicative_ok: bool | None
    verified: bool
    fallbacks: int
    retries: int
    errors: int
    tokens_in: int
    tokens_out: int
    latency_ms: float
    answered: bool


def _plain(value: Any) -> Any:
    return value


def route_of(result: RunResult) -> list[str]:
    if result.plan is None:
        return ["refuse"]
    if result.plan.action == "refuse":
        return ["refuse"]
    if result.plan.action == "clarify":
        return ["clarify"]
    return sorted({t.worker for t in result.plan.tasks})


def numbers_in(result: RunResult) -> list[float]:
    values: list[float] = []
    for res in result.results:
        for row in res.rows:
            values += [
                float(v)
                for v in row.values()
                if isinstance(v, int | float) and not isinstance(v, bool)
            ]
        values += [float(f.value) for f in res.facts if isinstance(f.value, int | float)]
    values += [float(f.value) for f in result.facts if isinstance(f.value, int | float)]
    return values


def strings_in(result: RunResult) -> set[str]:
    found: set[str] = set()
    for res in result.results:
        for row in res.rows:
            found |= {str(v) for v in row.values() if isinstance(v, str)}
    return found


def fact_found(fact: dict[str, Any], values: list[float], words: set[str]) -> bool:
    expected = fact["value"]
    if isinstance(expected, str):
        return expected in words
    tol = float(fact.get("tolerance_rel", 0.01))
    return any(abs(v - expected) <= max(abs(expected) * tol, 1e-9) + 0.005 for v in values)


def score_item(item: dict[str, Any], result: RunResult) -> ItemOutcome:
    expected_route = sorted(item["expected_route"])
    route = route_of(result)
    refuse_expected = expected_route == ["refuse"]
    route_ok = route == expected_route
    refused_ok = (route == ["refuse"]) if refuse_expected else None
    facts = item.get("expected_facts") or []
    values, words = numbers_in(result), strings_in(result)
    value_ok = (
        all(fact_found(f, values, words) for f in facts)
        if facts and result.answer.status == "answered"
        else (False if facts else None)
    )
    analytics = [r for r in result.results if r.worker == "analytics"]
    spec_valid = None
    if "analytics" in expected_route:
        spec_valid = bool(analytics) and all(
            r.status in ("ok", "empty") and r.path == "spec" for r in analytics
        )
    citations_ok = None
    if item.get("min_citations"):
        citations_ok = len(result.answer.citations) >= item["min_citations"]
    indicative_ok = None
    if item.get("requires_indicative_note"):
        indicative_ok = result.answer.indicative_only
    plan_events = [e for e in result.trace if e.name == "supervisor" and e.type == "llm"]
    first_try = result.plan_source == "llm" and len(plan_events) == 1
    m = result.metrics
    return ItemOutcome(
        item_id=item["id"],
        category=item["category"],
        route_ok=route_ok,
        refused_ok=refused_ok,
        plan_first_try=first_try,
        plan_source=result.plan_source,
        spec_valid=spec_valid,
        value_ok=value_ok,
        citations_ok=citations_ok,
        indicative_ok=indicative_ok,
        verified=result.verified,
        fallbacks=m["fallbacks"],
        retries=m["retries"],
        errors=m["errors"],
        tokens_in=m["tokens_in"],
        tokens_out=m["tokens_out"],
        latency_ms=m["total_ms"],
        answered=result.answer.status in ("answered", "refused", "clarify"),
    )


def _rate(values: list[bool | None]) -> float | None:
    known = [v for v in values if v is not None]
    return round(sum(known) / len(known), 3) if known else None


def summarize(outcomes: list[ItemOutcome]) -> dict[str, Any]:
    n = len(outcomes)
    latencies = sorted(o.latency_ms for o in outcomes)
    return {
        "items": n,
        "route_accuracy": _rate([o.route_ok for o in outcomes]),
        "refusal_accuracy": _rate([o.refused_ok for o in outcomes]),
        "plan_valid_first_try": _rate([o.plan_first_try for o in outcomes]),
        "router_fallback_rate": _rate([o.plan_source == "fallback_router" for o in outcomes]),
        "spec_valid_rate": _rate([o.spec_valid for o in outcomes]),
        "value_accuracy": _rate([o.value_ok for o in outcomes]),
        "citation_rate": _rate([o.citations_ok for o in outcomes]),
        "indicative_note_rate": _rate([o.indicative_ok for o in outcomes]),
        "verified_rate": _rate([o.verified for o in outcomes]),
        "retries_per_item": round(sum(o.retries for o in outcomes) / max(n, 1), 2),
        "fallbacks_per_item": round(sum(o.fallbacks for o in outcomes) / max(n, 1), 2),
        "tokens_out_per_item": round(sum(o.tokens_out for o in outcomes) / max(n, 1), 1),
        "latency_p50_ms": round(statistics.median(latencies), 0) if latencies else None,
        "latency_p95_ms": round(latencies[min(n - 1, int(0.95 * n))], 0) if latencies else None,
    }


def contexts_for(item: dict[str, Any]) -> RunContext:
    role = item.get("role", "analyst")
    return RunContext(role=role, seller_id=item.get("seller_id") if role == "seller" else None)  # type: ignore[arg-type]


def run_items(pipeline: AgentPipeline, items: list[dict[str, Any]]) -> list[ItemOutcome]:
    outcomes = []
    for item in items:
        try:
            ctx = contexts_for(item)
        except (ValidationError, ValueError):
            ctx = RunContext(role="seller", seller_id="unknown")
        result = pipeline.run(item["question"], ctx)
        outcomes.append(score_item(item, result))
    return outcomes


# Tool-call validity ---------------------------------------------------------------------------


@dataclass
class ProbeResult:
    attempted: int = 0
    called: int = 0
    right_tool: int = 0
    valid_args: int = 0
    executed: int = 0
    details: list[str] = field(default_factory=list)


def probe_tool_calls(
    llm: ChatModel, pipeline: AgentPipeline, items: list[dict[str, Any]], limit: int = 30
) -> ProbeResult:
    """Offers a worker its tools and checks that the model calls the right one with valid
    arguments, and that the call executes."""
    from .prompt_store import load_prompt
    from .tools import TOOL_FUNCTIONS, ToolError

    probe = ProbeResult()
    expected_tools = {
        "analytics": {"run_metric_query", "run_guarded_sql"},
        "reviews": {"search_reviews", "get_review_stats", "get_review_topics"},
        "forecast": {"forecast_revenue"},
    }
    chosen = [
        i
        for i in items
        if len(i["expected_route"]) == 1 and i["expected_route"][0] in expected_tools
    ][:limit]
    for item in chosen:
        worker = item["expected_route"][0]
        probe.attempted += 1
        prompt = load_prompt("tool_selection").render(
            instruction=item["question"], slots=json.dumps({})
        )
        try:
            response = llm.chat(
                [{"role": "user", "content": prompt}], tools=openai_tools(worker), max_tokens=500
            )
        except LLMError as exc:
            probe.details.append(f"{item['id']}: {exc}")
            continue
        if not response.tool_calls:
            probe.details.append(f"{item['id']}: no tool call")
            continue
        probe.called += 1
        call = response.tool_calls[0]
        if call.name in expected_tools[worker]:
            probe.right_tool += 1
        try:
            args = ARG_MODELS[call.name].model_validate(call.parsed())
        except (KeyError, ValueError, ValidationError) as exc:
            probe.details.append(
                f"{item['id']}: invalid arguments for {call.name}: {str(exc)[:80]}"
            )
            continue
        probe.valid_args += 1
        try:
            ctx = contexts_for(item)
            fn = TOOL_FUNCTIONS[call.name]
            kwargs = {k: getattr(args, k) for k in args.model_fields}
            fn(ctx, env=pipeline.env, **kwargs)
            probe.executed += 1
        except (ToolError, TypeError) as exc:
            probe.details.append(f"{item['id']}: {call.name} failed: {str(exc)[:80]}")
    return probe


# Throughput and memory ------------------------------------------------------------------------


def measure_throughput(llm: LLMClient, runs: int = 3) -> dict[str, float | None]:
    speeds, firsts = [], []
    for _ in range(runs + 1):  # the first call warms the server
        response = llm.chat(
            [{"role": "user", "content": THROUGHPUT_PROMPT}],
            max_tokens=200,
            stream=True,
            thinking=False,
        )
        if _ == 0:
            continue
        if response.tokens_per_second:
            speeds.append(response.tokens_per_second)
        if response.ttft_ms:
            firsts.append(response.ttft_ms)
    return {
        "tokens_per_second": round(statistics.median(speeds), 1) if speeds else None,
        "ttft_ms": round(statistics.median(firsts), 0) if firsts else None,
    }


def rss_mb(pid: int | None) -> float | None:
    if pid is None:
        return None
    out = subprocess.run(  # noqa: S603
        ["/bin/ps", "-o", "rss=", "-p", str(pid)], capture_output=True, text=True, check=False
    )
    return round(int(out.stdout.strip()) / 1024, 0) if out.stdout.strip().isdigit() else None


# Server handling and the report ---------------------------------------------------------------


def start_server(command: str, base_url: str, timeout: float = 300.0) -> subprocess.Popen[bytes]:
    import shlex

    import httpx

    proc = subprocess.Popen(
        shlex.split(command), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    )  # noqa: S603
    deadline = time.time() + timeout
    while time.time() < deadline:
        if proc.poll() is not None:
            raise RuntimeError("the model server exited during start-up")
        try:
            if httpx.get(f"{base_url}/models", timeout=2).status_code == 200:
                return proc
        except httpx.HTTPError:
            time.sleep(2)
    proc.terminate()
    raise TimeoutError("the model server did not become ready")


def render_report(rows: list[dict[str, Any]], meta: dict[str, Any]) -> str:
    columns = [
        ("route_accuracy", "Route"), ("refusal_accuracy", "Refusal"), ("plan_valid_first_try", "Plan 1st try"),
        ("spec_valid_rate", "Spec valid"), ("value_accuracy", "Values"), ("citation_rate", "Citations"),
        ("verified_rate", "Verified"), ("router_fallback_rate", "Fallback"),
    ]  # fmt: skip
    lines = [
        "| Model | Thinking | "
        + " | ".join(c for _, c in columns)
        + " | Tool call valid | Tok/s | TTFT ms | p50 ms | p95 ms | Mem MB |",
        "|---|---|" + "---|" * (len(columns) + 6),
    ]
    for r in rows:
        s = r["summary"]
        probe = r.get("probe") or {}
        valid = f"{probe['executed']}/{probe['attempted']}" if probe.get("attempted") else "n/a"
        cells = [("n/a" if s.get(k) is None else f"{s[k]:.2f}") for k, _ in columns]
        lines.append(
            f"| {r['label']} | {'on' if r['thinking'] else 'off'} | "
            + " | ".join(cells)
            + f" | {valid} | {r['throughput'].get('tokens_per_second') or 'n/a'} | {r['throughput'].get('ttft_ms') or 'n/a'}"
            f" | {s['latency_p50_ms']} | {s['latency_p95_ms']} | {r.get('memory_mb') or 'n/a'} |"
        )
    header = (
        f"Split: {meta['split']}, {meta['items']} items. Temperature 0, seed {meta['seed']}. "
        f"Run on {meta['date']}."
    )
    return header + "\n\n" + "\n".join(lines) + "\n"


def load_golden(split: str, path: Path = GOLDEN) -> list[dict[str, Any]]:
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]
    return [r for r in rows if r.get("split") == split]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--split", default="dev", choices=["dev"], help="only dev is used for model selection"
    )
    parser.add_argument(
        "--candidate", action="append", required=True, help="label=model-id (repeatable)"
    )
    parser.add_argument("--thinking", default="off,on", help="comma list of off,on")
    parser.add_argument("--launch", help="server command template with {model} and {port}")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument(
        "--limit", type=int, default=0, help="use only the first N items (smoke test)"
    )
    parser.add_argument("--out", type=Path, default=REPO_ROOT / "docs" / "BAKEOFF.generated.md")
    args = parser.parse_args(argv)

    from .fewshot import FewShotStore
    from .router import IntentRouter

    sys.path.insert(0, str(REPO_ROOT / "data" / "scripts"))
    from intent_data import INTENTS

    items = load_golden(args.split)
    if args.limit:
        items = items[: args.limit]
    if not items:
        print(f"No {args.split} items in {GOLDEN}. Run `make data-eval` first.")
        return 1
    base_url = f"http://localhost:{args.port}/v1"
    results: list[dict[str, Any]] = []
    for candidate in args.candidate:
        label, _, model_id = candidate.partition("=")
        proc = (
            start_server(args.launch.format(model=model_id, port=args.port), base_url)
            if args.launch
            else None
        )
        try:
            for thinking in [t.strip() == "on" for t in args.thinking.split(",")]:
                settings = AgentSettings(
                    llm_base_url=base_url, llm_model=model_id, llm_thinking=thinking
                )
                llm = LLMClient(settings)
                pipeline = AgentPipeline(
                    llm,
                    __import__("agent_core.tools", fromlist=["ToolEnv"]).ToolEnv(settings=settings),
                    router=IntentRouter(INTENTS),
                    fewshot=FewShotStore.from_file(),
                    config=PipelineConfig(thinking=thinking),
                )
                throughput = measure_throughput(llm)
                outcomes = run_items(pipeline, items)
                probe = probe_tool_calls(llm, pipeline, items)
                results.append(
                    {
                        "label": label,
                        "model": model_id,
                        "thinking": thinking,
                        "summary": summarize(outcomes),
                        "throughput": throughput,
                        "probe": probe.__dict__,
                        "memory_mb": rss_mb(proc.pid if proc else None),
                    }
                )
                print(
                    f"{label} thinking={'on' if thinking else 'off'}: {results[-1]['summary']}",
                    flush=True,
                )
        finally:
            if proc:
                proc.terminate()
    meta = {
        "split": args.split,
        "items": len(items),
        "seed": AgentSettings().llm_seed,
        "date": time.strftime("%Y-%m-%d"),
    }
    args.out.write_text(render_report(results, meta), encoding="utf-8")
    (args.out.with_suffix(".json")).write_text(
        json.dumps({"meta": meta, "results": results}, indent=2, default=str), encoding="utf-8"
    )
    print(f"Wrote {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
