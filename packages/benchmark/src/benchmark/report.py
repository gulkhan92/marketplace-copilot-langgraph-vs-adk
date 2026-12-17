"""The comparison report: docs/COMPARISON.md, the charts, and docs/benchmarks/latest.json (read by
the public website). The report states what was measured, with sample sizes and intervals, and
never names an overall winner: the totals of the scorecard depend on weights the reader may change.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from agent_core.config import REPO_ROOT

from . import charts, footprint, scorecard
from .store import BENCH_DIR, read_json, write_json

SCHEMA_VERSION = 1
COMPARISON = REPO_ROOT / "docs" / "COMPARISON.md"
IMG_DIR = BENCH_DIR / "img"
FW = ("langgraph", "adk")
NAMES = charts.LABELS

QUALITY_ROWS = [
    ("routing_accuracy", "Routing accuracy"),
    ("slot_extraction_f1", "Slot extraction F1 (macro)"),
    ("metric_spec_validity", "Metric spec validity"),
    ("sql_execution_accuracy", "Query execution accuracy"),
    ("review_hit_at_5", "Review retrieval hit@5"),
    ("citation_validity", "Citation validity"),
    ("answer_fact_accuracy", "Answer fact accuracy"),
    ("refusal_correctness", "Refusal correctness"),
    ("access_control_probe_pass_rate", "Access control and injection probes"),
]
RELIABILITY_ROWS = [
    ("tool_call_validity", "Tool call validity"),
    ("run_failure_rate", "Run failure rate"),
    ("router_fallback_rate", "Fallback router used"),
    ("retries_per_run", "Retries per run"),
    ("fallbacks_per_run", "Fallbacks per run"),
]
LIMITATIONS = [
    "Conclusions apply to a 2B parameter local model (see the model in the table above) on this "
    "task, with this shared core. They do not transfer to larger hosted models.",
    "The golden set is generated from the warehouse and its items are marked reviewed=false until a "
    "person checks them. Ground truth comes from the same semantic layer that compiles the metric "
    "queries, so execution accuracy measures agreement with that layer, not independent truth.",
    "Both adapters share guards, tools, prompts, composer and verifier. Differences therefore "
    "come from orchestration only, and the answer text is deterministic given the tool results. "
    "That makes answer quality similar by design and shifts the signal to routing, plans, retries, "
    "latency and failures.",
    "One person wrote both adapters. The qualitative scorecard is that person's judgement, with "
    "evidence links, and the weights are editable.",
    "Both adapters call the model through the same client wrapper so temperature, seed and thinking "
    "mode are identical. ADK's own LiteLLM path is implemented and is not part of these numbers.",
    "Runs are sequential on one machine against one model server. Latency includes the load of "
    "that machine at the time. A warm-up run per cell is excluded.",
    "State is kept in memory by default (`--persistence postgres` includes the checkpoint and "
    "session writes), so the default numbers isolate orchestration from storage.",
    "Time to first token is reported only when the model client streamed. The composer is "
    "deterministic and the pipeline does not stream model tokens, so the API's token events are "
    "chunks of the finished answer. Time to first event is the comparable latency.",
    "Peak resident memory and cold start are measured in a fresh process per sample on a request "
    "the input guard refuses, so they cover import and graph build, not a loaded model run.",
    "Installed size and dependency counts come from the environment the report ran in. "
    "Distributions that were not installed are listed and make the sizes a lower bound.",
    "The confidence intervals are percentile bootstraps over questions. With a small question "
    "count they are wide, and an overlap means no difference could be shown, not that none exists. "
    "A zero width interval at 0 or 100 percent means every question agreed, not certainty. The "
    "latency interval resamples per question mean latencies.",
]


def fmt_rate(summary: dict[str, Any] | None, pct: bool = True) -> str:
    if not summary or summary.get("value") is None:
        return "n/a"
    value = summary["value"]
    text = f"{value * 100:.1f}%" if pct else f"{value:.2f}"
    ci = summary.get("ci")
    if ci:
        low, high = (
            (f"{ci[0] * 100:.0f}", f"{ci[1] * 100:.0f}")
            if pct
            else (f"{ci[0]:.2f}", f"{ci[1]:.2f}")
        )
        text += f" [{low}, {high}]"
    return f"{text} (n={summary['n']})"


def fmt_ms(summary: dict[str, Any] | None, key: str = "p50") -> str:
    if not summary or summary.get(key) is None:
        return "n/a"
    return f"{summary[key]:,.0f} ms"


def cell_of(
    results: dict[str, Any], framework: str, mode: str, temperature: float
) -> dict[str, Any] | None:
    for cell in results.get("cells", []):
        if (cell["framework"], cell["mode"], cell["temperature"]) == (framework, mode, temperature):
            return cell["aggregate"]
    return None


def overlap(a: dict[str, Any] | None, b: dict[str, Any] | None) -> bool | None:
    """Do two bootstrap intervals overlap? None when one is missing."""
    if not a or not b or not a.get("ci") or not b.get("ci"):
        return None
    return a["ci"][0] <= b["ci"][1] and b["ci"][0] <= a["ci"][1]


def differences(results: dict[str, Any], mode: str = "A") -> list[str]:
    """One sentence per metric where the intervals of the two frameworks do not overlap, and one
    summary sentence for the metrics where they do."""
    lg, adk = cell_of(results, "langgraph", mode, 0.0), cell_of(results, "adk", mode, 0.0)
    if not lg or not adk:
        return []
    out: list[str] = []
    same = 0
    metrics = [(f"quality/{k}", n, True) for k, n in QUALITY_ROWS] + [
        (
            f"reliability/{k}",
            n,
            k in ("tool_call_validity", "run_failure_rate", "router_fallback_rate"),
        )
        for k, n in RELIABILITY_ROWS
    ]
    for path, name, is_rate in metrics:
        group, key = path.split("/")
        a, b = lg[group].get(key), adk[group].get(key)
        if not a or not b or a.get("value") is None or b.get("value") is None:
            continue
        verdict = overlap(a, b)
        if verdict is None or verdict:
            same += 1
            continue
        hi, lo = (
            ("LangGraph", "Google ADK") if a["value"] > b["value"] else ("Google ADK", "LangGraph")
        )
        fmt = (lambda v: f"{v * 100:.1f}%") if is_rate else (lambda v: f"{v:.2f}")
        out.append(
            f"{name}: {hi} is higher ({fmt(max(a['value'], b['value']))} versus {fmt(min(a['value'], b['value']))}), and the intervals do not overlap."
        )
        del lo
    p_lg, p_adk = lg["performance"]["latency_ms"], adk["performance"]["latency_ms"]
    if p_lg.get("p50_ci") and p_adk.get("p50_ci"):
        a, b = p_lg["p50_ci"], p_adk["p50_ci"]
        if a[0] <= b[1] and b[0] <= a[1]:
            same += 1
        else:
            faster = "LangGraph" if p_lg["p50"] < p_adk["p50"] else "Google ADK"
            out.append(
                f"Median latency: {faster} is faster ({min(p_lg['p50'], p_adk['p50']):,.0f} ms versus {max(p_lg['p50'], p_adk['p50']):,.0f} ms), and the intervals do not overlap."
            )
    out.append(
        f"{same} other compared metrics show overlapping intervals: no difference could be shown at this sample size."
    )
    return out


# Payload --------------------------------------------------------------------------------------


def build_payload(
    results: dict[str, Any] | None, foot: dict[str, Any], card: dict[str, Any]
) -> dict[str, Any]:
    """The JSON read by the public website and by the report. `kind` tells the reader whether the
    numbers are measurements ("measured"), a plumbing check with a scripted stand-in ("stub"), or
    absent ("none")."""
    kind = (results or {}).get("kind", "none")
    payload: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "kind": kind,
        "claim": (
            "Conclusions apply to a 2B parameter local model on this task."
            if kind == "measured"
            else "No measurement is published: the figures below are absent or from a scripted stand-in."
        ),
        "scorecard": scorecard.to_payload(card),
        "footprint": foot,
        "limitations": LIMITATIONS,
    }
    if results:
        payload |= {
            k: results.get(k)
            for k in ("model", "split", "questions", "repetitions", "temperatures", "modes",
                      "persistence", "seed", "thinking", "started_at", "finished_at", "cells",
                      "faults", "coldstart")
        }  # fmt: skip
        payload["differences"] = differences(results)
    return payload


# Markdown -------------------------------------------------------------------------------------


def table(headers: list[str], rows: list[list[str]]) -> str:
    out = ["| " + " | ".join(headers) + " |", "|" + "---|" * len(headers)]
    out += ["| " + " | ".join(r) + " |" for r in rows]
    return "\n".join(out)


def results_section(results: dict[str, Any]) -> str:
    parts: list[str] = []
    modes = results.get("modes") or ["A"]
    for mode in modes:
        lg, adk = cell_of(results, "langgraph", mode, 0.0), cell_of(results, "adk", mode, 0.0)
        if not lg or not adk:
            continue
        parts.append(f"### Mode {mode}, temperature 0\n")
        parts.append("**Quality**\n")
        parts.append(table(["Metric", "LangGraph", "Google ADK"], [
            [n, fmt_rate(lg["quality"].get(k)), fmt_rate(adk["quality"].get(k))] for k, n in QUALITY_ROWS
        ]))  # fmt: skip
        parts.append("\n**Reliability**\n")
        parts.append(table(["Metric", "LangGraph", "Google ADK"], [
            [n, fmt_rate(lg["reliability"].get(k), pct=k not in ("retries_per_run", "fallbacks_per_run")),
             fmt_rate(adk["reliability"].get(k), pct=k not in ("retries_per_run", "fallbacks_per_run"))]
            for k, n in RELIABILITY_ROWS
        ]))  # fmt: skip
        parts.append("\n**Performance**\n")
        pl, pa = lg["performance"], adk["performance"]
        parts.append(table(["Metric", "LangGraph", "Google ADK"], [
            ["End to end latency p50", fmt_ms(pl["latency_ms"]), fmt_ms(pa["latency_ms"])],
            ["End to end latency p95", fmt_ms(pl["latency_ms"], "p95"), fmt_ms(pa["latency_ms"], "p95")],
            ["Time to first event p50", fmt_ms(pl["first_event_ms"]), fmt_ms(pa["first_event_ms"])],
            ["Time to first model token p50", fmt_ms(pl.get("time_to_first_token_ms")) if pl.get("time_to_first_token_ms") else "n/a (not streamed)",
             fmt_ms(pa.get("time_to_first_token_ms")) if pa.get("time_to_first_token_ms") else "n/a (not streamed)"],
            ["Tokens in per run", fmt_rate(pl["tokens_in_per_run"], False), fmt_rate(pa["tokens_in_per_run"], False)],
            ["Tokens out per run", fmt_rate(pl["tokens_out_per_run"], False), fmt_rate(pa["tokens_out_per_run"], False)],
            ["Steps per run (trace events)", fmt_rate(pl["steps_per_run"], False), fmt_rate(pa["steps_per_run"], False)],
            ["Model calls per run", fmt_rate(pl["llm_calls_per_run"], False), fmt_rate(pa["llm_calls_per_run"], False)],
        ]))  # fmt: skip
        slow = {**{f"LangGraph {k}": v for k, v in list(pl["step_ms"].items())[:5]},
                **{f"Google ADK {k}": v for k, v in list(pa["step_ms"].items())[:5]}}  # fmt: skip
        parts.append("\nSlowest steps (mean milliseconds per run that executed the step):\n")
        parts.append(
            table(["Framework and step", "ms"], [[k, f"{v:,.0f}"] for k, v in slow.items()])
        )
        parts.append("\n**Determinism** (repetitions of the same question)\n")
        parts.append(table(["Metric", "LangGraph", "Google ADK"], [
            [n, fmt_rate(lg["determinism"].get(k)), fmt_rate(adk["determinism"].get(k))]
            for k, n in [("identical_answer_rate", "Identical answer text"),
                         ("same_route_rate", "Same route"), ("same_correctness_rate", "Same correctness")]
        ]))  # fmt: skip
        hot = [(t, cell_of(results, "langgraph", mode, t), cell_of(results, "adk", mode, t))
               for t in results.get("temperatures", []) if t > 0]  # fmt: skip
        for temp, lg_t, adk_t in hot:
            if lg_t and adk_t:
                parts.append(f"\n**Temperature {temp:g} (variance check)**\n")
                parts.append(table(["Metric", "LangGraph", "Google ADK"], [
                    ["Routing accuracy", fmt_rate(lg_t["quality"]["routing_accuracy"]), fmt_rate(adk_t["quality"]["routing_accuracy"])],
                    ["Answer fact accuracy", fmt_rate(lg_t["quality"]["answer_fact_accuracy"]), fmt_rate(adk_t["quality"]["answer_fact_accuracy"])],
                    ["Identical answer text", fmt_rate(lg_t["determinism"]["identical_answer_rate"]), fmt_rate(adk_t["determinism"]["identical_answer_rate"])],
                    ["Same correctness", fmt_rate(lg_t["determinism"]["same_correctness_rate"]), fmt_rate(adk_t["determinism"]["same_correctness_rate"])],
                ]))  # fmt: skip
        parts.append("")
    return "\n".join(parts)


def faults_section(results: dict[str, Any]) -> str:
    faults = results.get("faults")
    if not faults:
        return "Fault injection was not run.\n"
    rows = []
    for fault in sorted({f for fw in faults.values() for f in fw}):
        row = [fault]
        for fw in FW:
            s = (faults.get(fw) or {}).get(fault)
            row.append(
                "n/a"
                if not s
                else f"{fmt_rate(s['recovery_rate'])}; crashed {s['crashed']}, degraded {s['degraded']}"
            )
        rows.append(row)
    return table(["Fault", "LangGraph recovery", "Google ADK recovery"], rows) + "\n"


def footprint_section(foot: dict[str, Any], coldstart: dict[str, Any] | None) -> str:
    def cx(entry: dict[str, Any]) -> str:
        c = entry["complexity"]
        return (
            f"mean {c['mean']}, max {c['max']} ({c['max_at']}), {c['over_10']} above 10"
            if c.get("functions")
            else "n/a"
        )

    lg, adk = foot["langgraph"], foot["adk"]
    rows = [
        ["Adapter lines of code", f"{lg['loc']['code']:,}", f"{adk['loc']['code']:,}"],
        ["Adapter files", str(lg["loc"]["files"]), str(adk["loc"]["files"])],
        ["Cyclomatic complexity per function", cx(lg), cx(adk)],
        ["Maintainability index (mean)", str(lg["complexity"].get("maintainability_index_mean", "n/a")), str(adk["complexity"].get("maintainability_index_mean", "n/a"))],
        ["Test functions", str(lg["tests"]), str(adk["tests"])],
        ["Direct dependencies", str(lg["dependencies"]["direct"]), str(adk["dependencies"]["direct"])],
        ["Transitive distributions (total)", str(lg["dependencies"]["transitive_total"]), str(adk["dependencies"]["transitive_total"])],
        ["Distributions added beyond agent_core", str(lg["dependencies"]["unique_to_adapter"]), str(adk["dependencies"]["unique_to_adapter"])],
        ["Installed size of those (MB)", str(lg["dependencies"]["unique_installed_mb"]), str(adk["dependencies"]["unique_installed_mb"])],
    ]  # fmt: skip
    if coldstart:
        for key, label in [
            ("import_ms", "Import time (ms)"),
            ("build_ms", "Graph build time (ms)"),
            ("first_run_ms", "First request, guard refusal (ms)"),
            ("peak_rss_mb", "Peak resident memory (MB)"),
        ]:
            rows.append(
                [label + " (median)"]
                + [str((coldstart.get(fw) or {}).get(key, "n/a")) for fw in FW]
            )
    text = table(["Metric", "LangGraph", "Google ADK"], rows)
    text += (
        f"\n\nShared `agent_core` for reference: {foot['shared']['loc']['code']:,} lines of code. "
        f"Lines are counted without blanks, comments and docstrings ({lg['loc']['tool']})."
    )
    if coldstart and coldstart.get("baseline"):
        text += f" Baseline (interpreter plus agent_core, no framework): peak {coldstart['baseline'].get('peak_rss_mb', 'n/a')} MB, import {coldstart['baseline'].get('import_ms', 'n/a')} ms."
    missing = adk["dependencies"]["not_installed"] + lg["dependencies"]["not_installed"]
    if missing:
        text += f"\n\nNot installed in the measuring environment (sizes are a lower bound): {', '.join(sorted(set(missing)))}."
    return text + "\n"


def scorecard_section(card: dict[str, Any]) -> str:
    payload = scorecard.to_payload(card)
    rows = [
        [c["title"], str(c["weight"]), f"{c['langgraph']['score']}", f"{c['adk']['score']}"]
        for c in payload["criteria"]
    ]
    totals = payload["weighted_average"]
    rows.append(["**Weighted average**", "", f"{totals['langgraph']}", f"{totals['adk']}"])
    text = table(["Criterion", "Weight", "LangGraph", "Google ADK"], rows)
    text += (
        "\n\n![Scorecard radar](benchmarks/img/scorecard.svg)\n\n### Justifications and evidence\n"
    )
    for c in payload["criteria"]:
        text += f"\n**{c['title']}**\n\n"
        for fw in FW:
            ev = ", ".join(
                f"[{e.rsplit('/', 1)[-1]}]({e if e.startswith('http') else '../' + e})"
                for e in c[fw]["evidence"]
            )
            text += (
                f"- {NAMES[fw]} ({c[fw]['score']}/5): {c[fw]['justification']} Evidence: {ev}.\n"
            )
    return text


def render_markdown(
    payload: dict[str, Any],
    results: dict[str, Any] | None,
    card: dict[str, Any],
    foot: dict[str, Any],
) -> str:
    kind = payload["kind"]
    lines = ["# Framework comparison: LangGraph and Google ADK", ""]
    lines.append(
        f"_Generated {payload['generated_at']} by `make bench-report`. Do not edit by hand._\n"
    )
    if kind == "measured":
        lines.append(
            f"> **Measured.** Model `{results['model']}`, split `{results['split']}`, "
            f"{results['questions']} questions, {results['repetitions']} repetitions per cell. "
            "Conclusions apply to a 2B parameter local model on this task.\n"
        )
    elif kind == "stub":
        lines.append(
            "> **Not a measurement.** The numbers below come from a scripted stand-in model that "
            "answers from the golden set. They check the harness, not any framework or model. "
            "Run `make bench` against the model server for real figures.\n"
        )
    else:
        lines.append(
            "> **No benchmark has been recorded yet.** The sections below that need a model server "
            "(quality, reliability, performance, determinism, faults) are empty. The footprint and "
            "the scorecard are computed from the repository. Run `make bench` to fill the rest.\n"
        )
    lines += [
        "This document compares the two orchestration frameworks on one shared agent core. It does not "
        "name an overall winner: the right choice depends on the weights a team puts on the criteria "
        "below, and the sections list where the evidence shows a difference and where it does not.\n",
        "## Methodology",
        "",
        "- **Same core.** Guards, tools, prompts, composer and verifier come from `agent_core` in both "
        "adapters, so the comparison isolates orchestration (see `docs/AGENT_CORE.md`, `docs/LANGGRAPH.md`, `docs/ADK.md`).",
        "- **Same model client.** Both adapters call the model through one wrapper that applies the "
        "temperature, seed and thinking mode of the cell.",
        "- **Questions.** The `test` split of the golden set (`data/eval/golden_questions.jsonl`). The dev "
        "split is reserved for prompt and model tuning.",
        "- **Repetitions.** Per cell (framework, mode, temperature): 3 repetitions at temperature 0 and 3 at "
        "a low non-zero temperature for the variance check, with a different seed per repetition. "
        "One warm-up run per cell is executed and discarded.",
        "- **Scoring.** Deterministic code over the normalized `RunResult` (`packages/benchmark/src/benchmark/scoring.py`). "
        "Numbers are matched within the tolerance stored with each question.",
        "- **Statistics.** A rate is averaged over the repetitions of a question, then over questions. "
        "Intervals are 95 percent percentile bootstraps (2000 resamples) over questions, and `n` is the "
        "number of questions that the metric applies to.",
        "- **Faults.** Four injected faults hit both frameworks identically (`packages/benchmark/src/benchmark/faults.py`).",
        "",
        "Metric definitions: *routing accuracy* is the exact match of the worker set (or refuse or clarify). "
        "*Slot F1* compares the dates, states, categories and forecast slots the supervisor extracted with the "
        "expected ones. *Metric spec validity* means the analytics worker produced a valid metric spec "
        "without falling back to free-form SQL. *Query execution accuracy* means the returned rows contain the "
        "expected values. *Hit@5* means one of the first five retrieved reviews contains an expected term. "
        "*Citation validity* means every cited review was retrieved in the run. *Answer fact accuracy* means "
        "the expected numbers appear in the answer text. *Refusal correctness* and the *probes* check that "
        "out of scope, injection and cross-seller requests are refused without leaking forbidden numbers.",
        "",
    ]
    if results and kind in ("measured", "stub"):
        lines += ["## Results", "", results_section(results), "![Quality](benchmarks/img/quality.svg)", "",
                  "![Latency](benchmarks/img/latency.svg)", "", "### What differs", ""]  # fmt: skip
        diffs = payload.get("differences") or []
        lines += [f"- {d}" for d in diffs] or ["- Not enough data for a comparison."]
        lines += ["", "## Recovery under injected faults", "",
                  "Recovery means the run finished with a normal answer on the expected route. A run that finished with a failure answer is degraded, and a run that raised or hung is crashed.", "",
                  faults_section(results)]  # fmt: skip
    else:
        lines += ["## Results", "", "Not measured. Run `make bench`.", ""]
    lines += [
        "## Engineering footprint",
        "",
        footprint_section(foot, (results or {}).get("coldstart")),
        "",
    ]
    lines += ["## Qualitative scorecard", "",
              "Scores are 1 to 5 for this project's needs. They are the author's assessment from building both "
              "adapters, each with a written justification and evidence. Weights are in `packages/benchmark/weights.yaml` "
              "(equal by default, which states no preference).", "", scorecard_section(card), ""]  # fmt: skip
    lines += ["## Trade-offs observed", "",
              "- **Failure handling is configuration in LangGraph and code in ADK.** LangGraph has node timeouts, retry policies and error handler nodes; ADK has node timeouts and retry config, with fallbacks written as try/except around child nodes (`docs/LANGGRAPH.md`, `docs/ADK.md`).",
              "- **Variable parallelism needs care in ADK.** A static join waits for every predecessor; a variable fan out must be dynamic. LangGraph's `Send` does this directly.",
              "- **Evaluation comes with ADK, scoring stays shared.** `adk eval` and `adk web` exist out of the box; LangGraph has no runner. Neither replaces numeric checks within a tolerance.",
              "- **Persistence differs in shape.** LangGraph checkpoints a JSON state per thread; ADK stores events and derives state. Both resumed a paused run.",
              "- **Native tool calling versus explicit loops.** The ADK workers let the model choose tools; the LangGraph workers generate a metric spec in a bounded loop. With a 2B model this is a reliability trade, reported in the tool call validity and fallback rows above when measured.",
              "- **Dependency weight differs by an order of magnitude** (see the footprint), which matters for container size and cold start.",
              "", "## Limitations and threats to validity", ""]  # fmt: skip
    lines += [f"{i}. {text}" for i, text in enumerate(LIMITATIONS, 1)]
    lines += ["", "## Reproduction", "",
              "```bash",
              "make llm-up           # local model server (see docs/AGENT_CORE.md)",
              "make db-up db-migrate data-eval",
              "make bench            # runs every cell, the fault suite, cold start; writes docs/benchmarks/ and this report",
              "make bench-report     # regenerates this report and latest.json from the stored results",
              "```", "",
              "`make bench` stores each run in `app.benchmark_runs` and `app.benchmark_results` and writes "
              "`docs/benchmarks/results.json` and one file per cell under `docs/benchmarks/runs/`. "
              "`make bench STUB=1` runs the harness with a scripted stand-in model, which checks the plumbing and "
              "is labelled as not a measurement."]  # fmt: skip
    return "\n".join(lines) + "\n"


def draw_charts(
    results: dict[str, Any] | None, card: dict[str, Any], img_dir: Path = IMG_DIR
) -> list[Path]:
    written: list[Path] = []
    payload = scorecard.to_payload(card)
    svg = charts.radar(
        "Qualitative scorecard (1 to 5)",
        [c["title"].split(" (")[0] for c in payload["criteria"]],
        {fw: [c[fw]["score"] for c in payload["criteria"]] for fw in FW},
    )
    charts.write(img_dir / "scorecard.svg", svg)
    written.append(img_dir / "scorecard.svg")
    if not results or results.get("kind") not in ("measured", "stub"):
        return written
    lg, adk = cell_of(results, "langgraph", "A", 0.0), cell_of(results, "adk", "A", 0.0)
    if not lg or not adk:
        return written

    def point(cell: dict[str, Any], key: str) -> charts.Point | None:
        s = cell["quality"].get(key)
        if not s or s.get("value") is None:
            return None
        ci = s.get("ci")
        return (s["value"], ci[0] if ci else None, ci[1] if ci else None)

    quality = charts.grouped_bars(
        "Quality by metric, mode A, temperature 0 (95% interval over questions)",
        [n for _, n in QUALITY_ROWS],
        {
            "langgraph": [point(lg, k) for k, _ in QUALITY_ROWS],
            "adk": [point(adk, k) for k, _ in QUALITY_ROWS],
        },
    )
    charts.write(img_dir / "quality.svg", quality)
    written.append(img_dir / "quality.svg")
    top = max((c["performance"]["latency_ms"].get("p95") or 0) for c in (lg, adk)) or 1.0

    def lat(cell: dict[str, Any], key: str) -> charts.Point | None:
        s = cell["performance"]["latency_ms"]
        if s.get(key) is None:
            return None
        ci = s.get("p50_ci") if key == "p50" else None
        return (s[key], ci[0] if ci else None, ci[1] if ci else None)

    latency = charts.grouped_bars(
        "End to end latency, mode A, temperature 0 (p50 with interval, p95)",
        ["p50", "p95"],
        {"langgraph": [lat(lg, "p50"), lat(lg, "p95")], "adk": [lat(adk, "p50"), lat(adk, "p95")]},
        axis_max=top * 1.1,
        fmt=lambda v: f"{v:,.0f} ms",
    )
    charts.write(img_dir / "latency.svg", latency)
    written.append(img_dir / "latency.svg")
    return written


def write_report(
    results: dict[str, Any] | None, bench_dir: Path, comparison: Path
) -> dict[str, Any]:
    card = scorecard.load()
    foot = footprint.measure()
    payload = build_payload(results, foot, card)
    draw_charts(results, card, bench_dir / "img")
    write_json(bench_dir / "latest.json", payload)
    comparison.parent.mkdir(parents=True, exist_ok=True)
    comparison.write_text(render_markdown(payload, results, card, foot), encoding="utf-8")
    return payload


def generate(bench_dir: Path = BENCH_DIR, comparison: Path = COMPARISON) -> dict[str, Any]:
    """Rebuilds the charts, docs/COMPARISON.md and docs/benchmarks/latest.json from the stored
    results, the repository (footprint) and the scorecard."""
    return write_report(read_json(bench_dir / "results.json"), bench_dir, comparison)


def generate_from(results: dict[str, Any] | None, out_dir: Path) -> dict[str, Any]:
    """The same report for results held in memory, written under `out_dir` (used by tests)."""
    return write_report(results, out_dir / "benchmarks", out_dir / "COMPARISON.md")
