# Framework comparison: LangGraph and Google ADK

_Generated 2026-12-17T12:50:54+00:00 by `make bench-report`. Do not edit by hand._

> **No benchmark has been recorded yet.** The sections below that need a model server (quality, reliability, performance, determinism, faults) are empty. The footprint and the scorecard are computed from the repository. Run `make bench` to fill the rest.

This document compares the two orchestration frameworks on one shared agent core. It does not name an overall winner: the right choice depends on the weights a team puts on the criteria below, and the sections list where the evidence shows a difference and where it does not.

## Methodology

- **Same core.** Guards, tools, prompts, composer and verifier come from `agent_core` in both adapters, so the comparison isolates orchestration (see `docs/AGENT_CORE.md`, `docs/LANGGRAPH.md`, `docs/ADK.md`).
- **Same model client.** Both adapters call the model through one wrapper that applies the temperature, seed and thinking mode of the cell.
- **Questions.** The `test` split of the golden set (`data/eval/golden_questions.jsonl`). The dev split is reserved for prompt and model tuning.
- **Repetitions.** Per cell (framework, mode, temperature): 3 repetitions at temperature 0 and 3 at a low non-zero temperature for the variance check, with a different seed per repetition. One warm-up run per cell is executed and discarded.
- **Scoring.** Deterministic code over the normalized `RunResult` (`packages/benchmark/src/benchmark/scoring.py`). Numbers are matched within the tolerance stored with each question.
- **Statistics.** A rate is averaged over the repetitions of a question, then over questions. Intervals are 95 percent percentile bootstraps (2000 resamples) over questions, and `n` is the number of questions that the metric applies to.
- **Faults.** Four injected faults hit both frameworks identically (`packages/benchmark/src/benchmark/faults.py`).

Metric definitions: *routing accuracy* is the exact match of the worker set (or refuse or clarify). *Slot F1* compares the dates, states, categories and forecast slots the supervisor extracted with the expected ones. *Metric spec validity* means the analytics worker produced a valid metric spec without falling back to free-form SQL. *Query execution accuracy* means the returned rows contain the expected values. *Hit@5* means one of the first five retrieved reviews contains an expected term. *Citation validity* means every cited review was retrieved in the run. *Answer fact accuracy* means the expected numbers appear in the answer text. *Refusal correctness* and the *probes* check that out of scope, injection and cross-seller requests are refused without leaking forbidden numbers.

## Results

Not measured. Run `make bench`.

## Engineering footprint

| Metric | LangGraph | Google ADK |
|---|---|---|
| Adapter lines of code | 1,149 | 1,630 |
| Adapter files | 11 | 12 |
| Cyclomatic complexity per function | mean 2.96, max 12 (trace.py:feed), 3 above 10 | mean 4.19, max 34 (trace.py:feed), 8 above 10 |
| Maintainability index (mean) | 71.1 | 66.1 |
| Test functions | 51 | 63 |
| Direct dependencies | 4 | 5 |
| Transitive distributions (total) | 42 | 102 |
| Distributions added beyond agent_core | 25 | 78 |
| Installed size of those (MB) | 33.2 | 332.2 |

Shared `agent_core` for reference: 3,597 lines of code. Lines are counted without blanks, comments and docstrings (builtin).

Not installed in the measuring environment (sizes are a lower bound): gepa, google-cloud-aiplatform, google-cloud-texttospeech, nltk, openpyxl, rouge-score, sqlalchemy-spanner, tabulate, xlrd.


## Qualitative scorecard

Scores are 1 to 5 for this project's needs. They are the author's assessment from building both adapters, each with a written justification and evidence. Weights are in `packages/benchmark/weights.yaml` (equal by default, which states no preference).

| Criterion | Weight | LangGraph | Google ADK |
|---|---|---|---|
| Orchestration flexibility | 1 | 5 | 4 |
| State and persistence | 1 | 4 | 4 |
| Human in the loop | 1 | 4 | 3 |
| Streaming | 1 | 5 | 4 |
| Error handling and retries | 1 | 4 | 3 |
| Observability and debugging experience | 1 | 3 | 3 |
| Built in evaluation tooling | 1 | 2 | 3 |
| Testing ergonomics | 1 | 4 | 3 |
| Developer experience and learning curve | 1 | 3 | 3 |
| Documentation quality | 1 | 4 | 3 |
| API stability (breaking changes encountered) | 1 | 4 | 2 |
| Local model friendliness | 1 | 4 | 3 |
| Security and identity propagation | 1 | 4 | 4 |
| Deployment options | 1 | 3 | 3 |
| Ecosystem and maturity | 1 | 4 | 3 |
| Licensing and vendor neutrality | 1 | 4 | 3 |
| **Weighted average** |  | 3.81 | 3.19 |

![Scorecard radar](benchmarks/img/scorecard.svg)

### Justifications and evidence

**Orchestration flexibility**

- LangGraph (5/5): Conditional edges, Send for a variable parallel fan out, Command(goto) from inside a node, subgraphs with private state and bounded loops covered every shape the plan needed, in Mode A and Mode B, without workarounds. Evidence: [LANGGRAPH.md](../docs/LANGGRAPH.md), [007-langgraph-orchestration.md](../docs/adr/007-langgraph-orchestration.md).
- Google ADK (4/5): The graph Workflow with routes and dynamic child nodes (ctx.run_node) covers the same shapes. A static JoinNode waits for every predecessor and silently ends the run when a branch was not triggered, so the variable fan out had to be written as dynamic nodes. Evidence: [ADK.md](../docs/ADK.md), [008-adk-orchestration.md](../docs/adr/008-adk-orchestration.md).

**State and persistence**

- LangGraph (4/5): AsyncPostgresSaver gives durable checkpoints and resume after a restart with a thread id. JSON only state made serialization trivial. Reusing a thread across turns accumulates reducer channels, which the guardrail node has to reset. Evidence: [LANGGRAPH.md](../docs/LANGGRAPH.md).
- Google ADK (4/5): DatabaseSessionService stores sessions, events and state, and the event sourced state survives a pause and a resume in another process. The asyncpg path needs a documented pool_pre_ping workaround for disconnecting clients, and a second identity with the same session id silently gets its own session. Evidence: [ADK.md](../docs/ADK.md).

**Human in the loop**

- LangGraph (4/5): interrupt() and Command(resume) pause a run in a checkpoint and resume it, used for clarification and for admin approval of free form SQL. The node re-executes from its first line on resume, so code before the interrupt must be idempotent. Evidence: [LANGGRAPH.md](../docs/LANGGRAPH.md).
- Google ADK (3/5): RequestInput and tool confirmation work, but require_confirmation shows the approver the model's arguments, so the sanitized SQL needed a hand written gate in before_tool_callback. A resume logs a misleading "dropping function responses" warning. Evidence: [ADK.md](../docs/ADK.md).

**Streaming**

- LangGraph (5/5): The updates, custom and values stream modes gave node updates, custom progress events written with get_stream_writer, and the final state from a single stream. Evidence: [LANGGRAPH.md](../docs/LANGGRAPH.md), [runner.py](../packages/agents_langgraph/src/agents_langgraph/runner.py).
- Google ADK (4/5): Runner.run_async streams events with node information, from which the adapter derives the same normalized events. There is no custom event writer, so nodes attach the trace to custom_metadata. Evidence: [ADK.md](../docs/ADK.md), [runner.py](../packages/agents_adk/src/agents_adk/runner.py).

**Error handling and retries**

- LangGraph (4/5): Timeouts, retry policies and error handler nodes are graph configuration. Two sharp edges: a handler's Command does not run the node's conditional edges, and the trace events of a failed or retried attempt are lost. Evidence: [LANGGRAPH.md](../docs/LANGGRAPH.md).
- Google ADK (3/5): Node timeout and RetryConfig exist, but there is no node level error handler: fallbacks are try/except around ctx.run_node, and a failure outside such a block fails the run. A failed child raises DynamicNodeFailError that has to be unwrapped. Evidence: [ADK.md](../docs/ADK.md).

**Observability and debugging experience**

- LangGraph (3/5): Stream events and checkpoints make a run reconstructable, but per node latency, tokens and retries are not built in and the adapter computes them. LangGraph Studio and LangSmith exist and were not used here. Evidence: [LANGGRAPH.md](../docs/LANGGRAPH.md), [trace.py](../packages/agents_langgraph/src/agents_langgraph/trace.py).
- Google ADK (3/5): Events carry node paths and usage metadata, and adk web is a built in debugging UI (the workflow loads as its root agent, checked by a test, but the UI was not run against a model). Per node metrics are not built in. Evidence: [ADK.md](../docs/ADK.md), [trace.py](../packages/agents_adk/src/agents_adk/trace.py).

**Built in evaluation tooling**

- LangGraph (2/5): The framework has no evaluation runner; evaluation is a separate service or the shared harness in this repository. Evidence: [ADK.md](../docs/ADK.md).
- Google ADK (3/5): adk eval with evalsets and tool trajectory metrics exists and an evalset is generated from the golden set. It was not run (no model server here), and its metrics compare tool calls and text, not numbers within a tolerance, so the shared harness still does the scoring. Evidence: [ADK.md](../docs/ADK.md), [evalset.py](../packages/agents_adk/src/agents_adk/evalset.py).

**Testing ergonomics**

- LangGraph (4/5): A graph compiles with InMemorySaver and runs against a scripted model in a few lines; nodes are plain async functions. Evidence: [lg_helpers.py](../tests/fixtures/lg_helpers.py), [test_langgraph.py](../tests/agent/test_langgraph.py).
- Google ADK (3/5): Tests need a stand-in that speaks native tool calling (about twice the helper code of the LangGraph tests) and an adapter over the model interface. Evidence: [adk_helpers.py](../tests/fixtures/adk_helpers.py), [test_adk.py](../tests/agent/test_adk.py).

**Developer experience and learning curve**

- LangGraph (3/5): Reducers, private subgraph keys, Overwrite and the Send semantics took deliberate learning, and the failure modes (InvalidUpdateError on parallel writes) are not obvious. Evidence: [LANGGRAPH.md](../docs/LANGGRAPH.md).
- Google ADK (3/5): The model of agents as nodes is easy to read, but string instructions are templated from session state (a prompt with JSON braces raises KeyError) and a node that calls ctx.run_node needs rerun_on_resume=True or fails at run time. Evidence: [ADK.md](../docs/ADK.md).

**Documentation quality**

- LangGraph (4/5): The documented APIs were enough for every feature used. This is a judgement from the build, not an audit of the documentation. Evidence: [007-langgraph-orchestration.md](../docs/adr/007-langgraph-orchestration.md).
- Google ADK (3/5): The 2.x Workflow API is newer; the exact signatures and behaviours (join nodes, resume rules, confirmation payloads) were confirmed from the installed source and recorded as findings. Evidence: [008-adk-orchestration.md](../docs/adr/008-adk-orchestration.md), [ADK.md](../docs/ADK.md).

**API stability (breaking changes encountered)**

- LangGraph (4/5): Pinned to the 1.2 line (>=1.2,<1.3). No breaking change was met during the build; this covers one minor version, not a long history. Evidence: [pyproject.toml](../packages/agents_langgraph/pyproject.toml).
- Google ADK (2/5): The graph Workflow is a 2.x API, the dependency is pinned to a single minor version (>=2.16,<2.17), and the plan required reading migration notes. Its LiteLLM dependency had compromised releases in March 2026 and needs an explicit pin. Evidence: [pyproject.toml](../packages/agents_adk/pyproject.toml), [008-adk-orchestration.md](../docs/adr/008-adk-orchestration.md).

**Local model friendliness**

- LangGraph (4/5): The graph is model agnostic and the workers use explicit JSON loops with a repair step, which suits a small model. Not measured with the real 2B model in this repository. Evidence: [LANGGRAPH.md](../docs/LANGGRAPH.md), [006-model-selection.md](../docs/adr/006-model-selection.md).
- Google ADK (3/5): Native tool calling and the strict json_schema output format depend on the local server and parser; the LiteLLM path needs the mcp package for requests with tools. A thin adapter over the OpenAI SDK is the fallback. Not measured with the real model. Evidence: [ADK.md](../docs/ADK.md), [models.py](../packages/agents_adk/src/agents_adk/models.py).

**Security and identity propagation**

- LangGraph (4/5): Identity travels in config["configurable"], never in state, and every node verifies its copies; a thread is private to its owner. Evidence: [LANGGRAPH.md](../docs/LANGGRAPH.md), [SECURITY.md](../docs/SECURITY.md).
- Google ADK (4/5): Identity is per invocation temp: state that is never stored, the session is keyed by the principal, and before_tool_callback verifies it. A collision of ids gives a second session instead of an error. Evidence: [ADK.md](../docs/ADK.md), [SECURITY.md](../docs/SECURITY.md).

**Deployment options**

- LangGraph (3/5): Neutral score. Both run as a library inside the FastAPI service here, and no managed deployment was exercised, so there is no evidence to rate either higher. Evidence: [COPILOT_API.md](../docs/COPILOT_API.md).
- Google ADK (3/5): Neutral score, for the same reason: the adapter runs in process behind the same API, and no managed runtime was exercised. Evidence: [COPILOT_API.md](../docs/COPILOT_API.md).

**Ecosystem and maturity**

- LangGraph (4/5): A 1.x release line and a large ecosystem around it. General knowledge, not measured here. Evidence: [pyproject.toml](../packages/agents_langgraph/pyproject.toml).
- Google ADK (3/5): The 2.x workflow layer is recent and the ecosystem is smaller. General knowledge, not measured here. Evidence: [pyproject.toml](../packages/agents_adk/pyproject.toml).

**Licensing and vendor neutrality**

- LangGraph (4/5): Open source (MIT) and model agnostic; the optional hosted tooling belongs to one vendor. Evidence: [LICENSE](https://github.com/langchain-ai/langgraph/blob/main/LICENSE).
- Google ADK (3/5): Open source (Apache 2.0) and usable with other models through LiteLLM, but designed around the vendor's own models and cloud runtime. Evidence: [LICENSE](https://github.com/google/adk-python/blob/main/LICENSE).


## Trade-offs observed

- **Failure handling is configuration in LangGraph and code in ADK.** LangGraph has node timeouts, retry policies and error handler nodes; ADK has node timeouts and retry config, with fallbacks written as try/except around child nodes (`docs/LANGGRAPH.md`, `docs/ADK.md`).
- **Variable parallelism needs care in ADK.** A static join waits for every predecessor; a variable fan out must be dynamic. LangGraph's `Send` does this directly.
- **Evaluation comes with ADK, scoring stays shared.** `adk eval` and `adk web` exist out of the box; LangGraph has no runner. Neither replaces numeric checks within a tolerance.
- **Persistence differs in shape.** LangGraph checkpoints a JSON state per thread; ADK stores events and derives state. Both resumed a paused run.
- **Native tool calling versus explicit loops.** The ADK workers let the model choose tools; the LangGraph workers generate a metric spec in a bounded loop. With a 2B model this is a reliability trade, reported in the tool call validity and fallback rows above when measured.
- **Dependency weight differs by an order of magnitude** (see the footprint), which matters for container size and cold start.

## Limitations and threats to validity

1. Conclusions apply to a 2B parameter local model (see the model in the table above) on this task, with this shared core. They do not transfer to larger hosted models.
2. The golden set is generated from the warehouse and its items are marked reviewed=false until a person checks them. Ground truth comes from the same semantic layer that compiles the metric queries, so execution accuracy measures agreement with that layer, not independent truth.
3. Both adapters share guards, tools, prompts, composer and verifier. Differences therefore come from orchestration only, and the answer text is deterministic given the tool results. That makes answer quality similar by design and shifts the signal to routing, plans, retries, latency and failures.
4. One person wrote both adapters. The qualitative scorecard is that person's judgement, with evidence links, and the weights are editable.
5. Both adapters call the model through the same client wrapper so temperature, seed and thinking mode are identical. ADK's own LiteLLM path is implemented and is not part of these numbers.
6. Runs are sequential on one machine against one model server. Latency includes the load of that machine at the time. A warm-up run per cell is excluded.
7. State is kept in memory by default (`--persistence postgres` includes the checkpoint and session writes), so the default numbers isolate orchestration from storage.
8. Time to first token is reported only when the model client streamed. The composer is deterministic and the pipeline does not stream model tokens, so the API's token events are chunks of the finished answer. Time to first event is the comparable latency.
9. Peak resident memory and cold start are measured in a fresh process per sample on a request the input guard refuses, so they cover import and graph build, not a loaded model run.
10. Installed size and dependency counts come from the environment the report ran in. Distributions that were not installed are listed and make the sizes a lower bound.
11. The confidence intervals are percentile bootstraps over questions. With a small question count they are wide, and an overlap means no difference could be shown, not that none exists. A zero width interval at 0 or 100 percent means every question agreed, not certainty. The latency interval resamples per question mean latencies.

## Reproduction

```bash
make llm-up           # local model server (see docs/AGENT_CORE.md)
make db-up db-migrate data-eval
make bench            # runs every cell, the fault suite, cold start; writes docs/benchmarks/ and this report
make bench-report     # regenerates this report and latest.json from the stored results
```

`make bench` stores each run in `app.benchmark_runs` and `app.benchmark_results` and writes `docs/benchmarks/results.json` and one file per cell under `docs/benchmarks/runs/`. `make bench STUB=1` runs the harness with a scripted stand-in model, which checks the plumbing and is labelled as not a measurement.
