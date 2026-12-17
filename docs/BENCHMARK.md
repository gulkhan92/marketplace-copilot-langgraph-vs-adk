# Benchmark harness

`packages/benchmark` runs the golden test split through both framework adapters and writes
`docs/COMPARISON.md`. This page documents how the harness works. The results and the conclusions
are in the generated report, never here.

## Commands

| Command | What it does |
|---|---|
| `make bench` | Measures every cell, the fault suite, cold start and memory, stores the runs in `app.benchmark_runs` and `app.benchmark_results`, exports JSON to `docs/benchmarks/`, then writes the report. |
| `make bench-report` | Rebuilds `docs/COMPARISON.md`, the charts and `docs/benchmarks/latest.json` from the stored results. Works without a model server. |
| `make bench STUB=1` | Same, with a scripted stand-in model. It checks the plumbing and the report is labelled "Not a measurement". |
| `python -m benchmark footprint` / `coldstart` | Prints the footprint or the cold start measurement as JSON. |

`make bench` needs the golden set (`make data-eval`), the migrated database and the model server
(`make llm-up`). Options go in `BENCH_ARGS`, for example `BENCH_ARGS="--modes A B --persistence postgres --limit 20"`.
Each cell is one framework, one mode and one temperature.

## What is measured

Per cell: 1 warm-up run (discarded) and 3 repetitions of every question, at temperature 0 and at
a low non-zero temperature (0.3), with a different seed per repetition. Every model call of both
adapters goes through `ConfiguredLLM`, which applies the cell's temperature, seed and thinking mode.

| Group | Metrics |
|---|---|
| Quality | routing accuracy, slot extraction F1, metric spec validity, query execution accuracy, review hit@5, citation validity, answer fact accuracy, refusal correctness, access control and injection probe pass rate |
| Reliability | tool call validity, retries per run, fallback router usage, run failure rate, recovery under four injected faults |
| Performance | end to end latency p50 and p95, time to first event, time to first model token (only when streamed), per step latency, tokens in and out, steps per run, peak resident memory, cold start |
| Determinism | identical answer text, same route and same correctness across repetitions, and the quality change at the non-zero temperature |
| Footprint | adapter lines of code, cyclomatic complexity and maintainability index (radon), dependency count and installed size, test count |

Scoring is deterministic code (`scoring.py`) over the normalized `RunResult`, the same function for
both frameworks. The harness drives `astream`, the entry point the Copilot API uses, and times it
from outside.

### Faults

| Fault | Injection | Persistence |
|---|---|---|
| `tool_timeout` | the first database connection raises `QueryCanceled` | transient |
| `malformed_llm` | the first model reply is not valid JSON | transient |
| `database_error` | the first two connections raise `OperationalError` | transient |
| `worker_crash` | the reviews worker's connection raises `RuntimeError` | permanent |

Faults wrap the model client or the tool environment of the shared pipeline, so both adapters
face the same fault. An outcome is `recovered` (normal answer on the expected route), `degraded`
(failure answer or wrong route), `crashed` (the run raised or hung) or `not_triggered` (the run
never reached the fault, excluded from the rates).

### Statistics

A rate is averaged over the repetitions of each question, then over questions. The 95 percent
interval is a percentile bootstrap (2000 resamples, fixed seed) that resamples questions, because
repetitions of one question are not independent. `n` in the report is the number of questions the
metric applies to. Latency percentiles use all runs; the interval of the median resamples
per question mean latencies.

## Storage and exports

* `app.benchmark_runs`: one row per cell (framework, mode, model, split, temperature, config).
* `app.benchmark_results`: one row per question and repetition with `scores`, `metrics` and the
  normalized `trace`. Rows are written as the schema owner.
* `docs/benchmarks/results.json`: the cells' aggregates, the fault summaries and the cold start.
* `docs/benchmarks/runs/<cell>.json`: every run of a cell without the trace.
* `docs/benchmarks/latest.json`: what the public website reads (schema below).
* `docs/benchmarks/img/*.svg`: the report's charts, written without a plotting library.

### `latest.json`

`schema_version` (1), `generated_at`, `kind` (`measured`, `stub` or `none`), `claim`, `model`,
`split`, `questions`, `repetitions`, `temperatures`, `modes`, `cells[]` (each with `framework`,
`mode`, `temperature` and an `aggregate` of `quality`, `reliability`, `performance`,
`determinism`, `by_category`), `faults`, `coldstart`, `differences[]`, `footprint`, `scorecard`
(scale, basis, weights, weighted average, criteria with score, justification and evidence per
framework) and `limitations[]`. A consumer must show the `claim` and must not present a `stub` or
`none` payload as a result.

## Scorecard

`packages/benchmark/scorecard.yaml` holds the 16 criteria of the plan. Each framework gets a score
from 1 to 5, a written justification and evidence (repository paths, checked to exist, or an
external link that is not re-verified). The scores are the author's assessment from building both
adapters. `packages/benchmark/weights.yaml` holds the weights (equal by default) and the report
recomputes the weighted averages from it. The loader rejects a score outside 1 to 5, a missing
justification or evidence, an evidence path that does not exist, and unknown or missing criteria.

## Deviations from the plan

* **No `cloc` requirement.** Lines of code are counted with the same definition (no blanks,
  comments or docstrings) by a built-in counter. `cloc` is used instead when it is on the PATH.
* **Charts are SVG** written by `charts.py`, so the report has no plotting dependency.
* **Time to first token** is reported only when the model client streamed. The pipeline does not
  stream model tokens, so the report states it as not applicable and uses time to first event.
* **Both adapters use the shared model client** (`ChatModelLlm` for ADK) so that temperature and
  seed are identical. ADK's LiteLLM path exists and is not part of the benchmark.
* **State is in memory by default** (`--persistence postgres` writes the checkpoints and sessions
  to Postgres) so the default isolates orchestration from storage.
* **Peak memory and cold start** come from a fresh process per sample on a guard-refused request,
  which needs no model server.

## Limitations of the harness

The list in `docs/COMPARISON.md` ("Limitations and threats to validity") is generated with the
report. The main points: the conclusions apply to a 2B local model on this task; ground truth comes
from the same semantic layer that compiles metric queries; both adapters share their core, so the
signal is orchestration; one person wrote both adapters and the scorecard.

## Tests

`packages/benchmark/tests` (no database): statistics, scoring, aggregation, fault injection,
footprint, scorecard validation, charts, report rendering. `tests/agent/test_benchmark.py`
(test warehouse, scripted oracle model): both frameworks through the harness, identical scores from
the same core, temperature and seed reaching every model call, every fault on both frameworks,
timeouts and exceptions counted, storage in the benchmark tables and the whole command writing a
report. These check the harness. They do not say anything about a model or a framework.
