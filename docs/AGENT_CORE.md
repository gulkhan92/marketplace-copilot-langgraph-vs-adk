# Agent core

`packages/agent_core` holds everything the two agent implementations share: data contracts,
prompts, tools, guards, the model client, the fallback router, the metrics collector and a
reference pipeline. The LangGraph and Google ADK packages (later phases) contain only
orchestration code. Everything here runs without either framework.

## Layout

| Module | Purpose |
|---|---|
| `schemas.py` | `RunContext`, `SupervisorPlan`, `WorkerTask`, `WorkerResult`, `FinalAnswer`, `ChartSpec`, `Citation`, `Fact`, `TraceEvent` |
| `semantic.py` | Metric definitions compiled to parameterized SQL (shared with the API) |
| `tools.py` | `list_metrics`, `run_metric_query`, `run_guarded_sql`, `search_reviews`, `get_review_topics`, `get_review_stats`, `forecast_revenue` |
| `toolspecs.py` | The same tools as OpenAI function definitions, at most four per worker |
| `guards.py` | Input guard, SQL guard, PII scrubber, untrusted text wrapper, output verifier |
| `llm.py` | Client for the local OpenAI-compatible server, JSON extraction, validate-and-repair loop |
| `prompts/`, `prompt_store.py` | Versioned prompt files with `{{slot}}` placeholders |
| `router.py` | Rules plus nearest-neighbor fallback router and rule based slot extraction |
| `fewshot.py`, `embeddings.py` | Few-shot retrieval over the dev-split examples, embedding providers |
| `composer.py` | Deterministic answer and chart construction |
| `recorder.py` | Trace events and run metrics |
| `pipeline.py` | Reference pipeline (Mode A) and a command line entry point |
| `bakeoff.py` | Model bake-off harness |
| `testing.py` | Stand-in models for tests |

## Run it without a framework

```
make llm-up                     # start the local model server (separate terminal)
make llm-smoke                  # chat and tool-call smoke test with latency and tokens per second
make ask Q="What was GMV in 2017?" ROLE=analyst
```

## Pipeline

1. **Input guard** (code): length, control characters, injection, exfiltration, role escalation,
   SQL, customer data and administration requests. Viewers are refused. Quoted review text that
   contains instructions is removed, the rest of the question is kept.
2. **Supervisor** (model): returns a `SupervisorPlan` (answer, clarify or refuse, rephrased query,
   slots, one to three tasks). Output is validated with Pydantic and repaired up to twice with the
   validation error appended. When it still fails, the **fallback router** builds the plan and the
   fallback is counted.
3. **Workers**. Each has at most four tools.
   * Analytics: the model writes a `MetricQuerySpec`; slots from the plan are enforced; the spec is
     compiled and run. After two failed attempts, the model writes one SELECT that passes the SQL
     guard (fallback path, measured separately).
   * Reviews: statistics, hybrid search with Portuguese terms, topics, then a grounded summary in
     which review text is delimited as data. Only retrieved review ids can be cited. The worker has
     no SQL tool.
   * Forecast: the forecast tool runs, the answer carries an indicative-only note.
4. **Composer** (code): numbers, tables, charts and citations come from worker data. A model may
   rewrite the prose when `composer_llm` is on.
5. **Verifier** (code): every number must match a worker fact within rounding, every citation must
   have been retrieved. On failure the polished text is dropped, and when the deterministic text
   fails too the answer is a safe message.
6. Personal data is scrubbed from the final text.

## Identity and scope

`RunContext` (user, role, seller) reaches every tool. A tool opens a **read-only** transaction
as a least-privilege role and sets `app.role` and `app.seller_id` transaction-locally, so Row Level
Security applies whatever the model does:

| Tool group | Database role | Can read |
|---|---|---|
| analytics tools | `agent_ro` | `analytics` views only |
| review tools | `agent_reviews` | the four `rag` review tables only |

Both roles are non-owners without `BYPASSRLS`. A statement timeout (5 s default), a row limit and a
size limit apply to every result. Identifier columns (`customer_unique_id`, `customer_id`, zip
prefixes) are never returned.

## Reliability measures

Temperature 0 and a fixed seed. Thinking mode is set explicitly per call (`LLM_THINKING`). Short
prompts with the schema in the prompt and few-shot examples retrieved from the dev split. Every
model output is validated. Counted per run: latency per step, time to first token, tokens in and
out, tool calls, retries, fallbacks and errors (`RunRecorder.summary()`).

## Testing

`make test` runs the unit tests (guards with the adversarial probes in `data/eval`, prompts,
router, client against a stub server, recorder). `make test-db` runs the tools and the pipeline
against the test warehouse. The pipeline tests use stand-in models: an oracle that answers from
the golden expectations (verifying plumbing end to end) and scripted models that return invalid
JSON, wrong specs, dangerous SQL or invented numbers (verifying the guards and fallbacks). They do
not measure the quality of a real model, which is the job of the bake-off (`docs/BAKEOFF.md`).

## Step functions for framework adapters

`AgentPipeline.run` is a sequence of public steps that the framework adapters call from their own
orchestration: `plan_with_llm`, `plan_fallback`, `run_task`, `analytics_messages`,
`analytics_attempt`, `repair_messages`, `sql_messages`, `sql_draft`, `sql_run`, `reviews_retrieve`,
`reviews_summarize`, `compose_draft` and `verify_final`. `tools.check_sql` validates a free-form
statement without running it (used to show an approver the exact SQL), and
`recorder.summarize_events` computes the run metrics from a trace alone. See `docs/LANGGRAPH.md`.
