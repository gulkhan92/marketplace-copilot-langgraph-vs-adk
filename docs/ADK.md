# Google ADK implementation

Package: `packages/agents_adk`. Like the LangGraph adapter it contains orchestration only: the
guards, tools, prompts, composer and verifier come from `agent_core` (`docs/AGENT_CORE.md`), so the
comparison isolates the orchestration layer. Pinned: `google-adk` 2.16.x (extras `db` and `eval`),
`litellm` `>=1.84,<1.106.3` (never 1.82.7 or 1.82.8, compromised in March 2026; a test checks the
installed version), `mcp` (LiteLLM imports it when a request carries tools).

```python
copilot = AdkCopilot(
    pipeline, model=build_litellm(settings), session_service=make_session_service(settings)
)
async for event in copilot.astream("question", ctx, thread_id=conversation_id, mode="A"):
    ...
result = await copilot.arun("question", ctx)  # the same RunResult as agent_core and LangGraph
```

`make adk-ask Q="What was GMV in 2017?"` runs one question and prints the normalized trace.
`make adk-setup` creates the session tables (it also runs at the end of `make db-migrate`).
`make adk-evalset` writes the ADK evalset from the golden set. The interface (`astream`, `arun`,
`astream_resume`, `aresume`, `pending_interrupts`, `messages`, the `RunResult` and the stream event
types) is the one of `LangGraphCopilot`.

## Workflow

```mermaid
flowchart TD
    S([START]) --> G[guardrail]
    G -->|blocked| E([end])
    G -->|ok, Mode A| U[understand]
    G -->|ok, Mode B| K[coordinator]
    U -->|answer| D[dispatch]
    K -->|answer| D
    U -->|refuse| R[refuse]
    U -->|clarify| C[clarify]
    K -->|refuse, clarify| R
    C -->|reply: RequestInput| G
    C -->|no reply| E
    D -->|parallel worker agents| W[(analytics / reviews / forecast)]
    D --> CO[compose] --> V[verify]
```

- **guardrail** (function node): the input guard in code. Its answer for a blocked input is the
  final event, so a blocked request never reaches a model.
- **understand** (`BaseNode`): runs the supervisor `LlmAgent` (`output_schema=SupervisorPlan`) with
  `ctx.run_node`, asks again with the validation error up to twice, and falls back to the embedding
  router. In Mode B, **coordinator** replaces it: an `LlmAgent` with one delegation tool per worker
  decides which workers run; no delegation means the router plans.
- **dispatch** (`BaseNode`): one worker `LlmAgent` per task, run in parallel with `ctx.run_node`
  (a task list may hold two tasks for the same worker). Each worker is a single-turn agent with at
  most four tools and native tool calling; the model picks the tool and its arguments. A worker that
  yields no result falls back to the shared worker logic of `agent_core`, and the fallback is
  counted. The review worker adds a second agent with `output_schema=ReviewSummary` for the grounded
  summary.
- **compose**, **verify** (function nodes): the deterministic composer and the output verifier of
  `agent_core`. The final event carries the answer as model content (what `adk web` shows) and the
  envelope as output.

State between nodes is one JSON envelope on the edges, so a run is fully event sourced.

## ADK features used on purpose

| Feature | Where | Why |
|---|---|---|
| `Workflow` graph with routes | `workflow.py` | Routing by the route of a node's event; a back edge (clarify to guardrail) is the clarification loop. |
| `LlmAgent` as node, `output_schema` | supervisor, review summary | ADK validates the output against the Pydantic schema. |
| `LlmAgent` single turn with tools | workers | Native tool calling, at most four tools. |
| Callable `instruction` | all agents | A string instruction is templated with `{state_key}` and would break on the braces of the JSON schema in a prompt. |
| `before_model_callback` | workers, coordinator | Step cap of the tool calling loop (returns a canned response after N calls). |
| `before_tool_callback` | workers | Identity check, argument validation against the shared argument models (errors go back to the model as a tool result), SQL guard, audit trail in state, approval gate. |
| `BaseNode.timeout`, `RetryConfig` | agent nodes, dispatch | Per node wall clock limit. A timed out child raises `NodeTimeoutError` inside `run_node`, which the parent handles. |
| `ctx.run_node` | understand, dispatch | Dynamic, parallel child agents with a per child timeout. |
| `RequestInput` | clarify | Pauses the run with the question; the reply resumes the node (`rerun_on_resume`). |
| Tool confirmation (`request_confirmation`) | SQL approval | Pauses with the sanitized statement until an admin answers. |
| `DatabaseSessionService` (asyncpg, schema `adk`) | `session.py` | Durable sessions, events and state. |
| Session state scopes | `temp:` for identity and flags, none for the history | `temp:` is per invocation and never stored. |

### Human in the loop

- **Clarification.** With `interactive=True`, a clarify plan pauses the run with
  `{"type": "clarification", "question": ...}`. The reply goes back through the guardrail. One round.
- **SQL approval.** With `require_sql_approval=True`, `run_guarded_sql` first passes the SQL guard,
  the statement is replaced by its sanitized form, and the callback requests a confirmation that
  carries it. Only an admin can answer (`aresume(thread, True, owner_ctx, approver=admin_ctx)`); the
  data scope stays the owner's. Rejected SQL is never offered. The fallback worker logic has free
  form SQL disabled while approval is required, so nothing bypasses the gate.
- Both are off by default.

## Identity

The trusted entry point puts the identity into the session state of each invocation under
`temp:identity` (never persisted) and keys the session by it (`user_id` is the principal), so another
identity does not reach a conversation: it gets a new, empty session under the same id instead of an
error. Function nodes read the identity from state, the worker tools close over it (a model cannot
choose it), and the tool guard compares it with the state. The `adk web` and `adk eval` tools run the
workflow without that entry point; `adk_apps/marketplace_copilot` therefore sets a default analyst
identity, which no deployment imports. Without an identity a run fails.

## Persistence

`make_session_service` returns a `DatabaseSessionService` on `postgresql+asyncpg://` as `app_user`,
with `search_path=adk,public` set through `connect_args`, so the tables live in schema `adk` (the role
has `CREATE` there). `pool_pre_ping=False` is the documented workaround if a streaming client that
disconnects raises `MissingGreenlet`; the default keeps the pre-ping. The tests show a run pausing in
one engine and workflow instance and resuming in another, and that the identity is not in the stored
state.

## Trace

`trace.EventNormalizer` maps ADK events to `TraceEvent`s: nodes attach the shared trace in
`Event.custom_metadata["trace"]` (guard, plan, fallbacks, verify); a model event becomes an `llm`
event (tokens from `usage_metadata`, latency from the adapter or the gap since the previous event);
a function response becomes a `tool` event timed against its function call; the node comes from
`node_info.path`. The final `RunResult` is rebuilt from the events stored in the session, so a run
that paused and resumed reports its whole trace. The metrics come from the same trace through
`summarize_events`, as for LangGraph.

## Models

`build_litellm` is the plan default (`LiteLlm(model="openai/<name>", api_base=..., api_key=...)` with
temperature 0, the seed and `chat_template_kwargs.enable_thinking`). A test runs it against a stub
OpenAI compatible server and checks the request (tools, structured output as `response_format`,
seed, thinking switch) and the parsed tool call. `ChatModelLlm` is the thin custom adapter: an ADK
`BaseLlm` over any `agent_core` model client. It is what the tests and the benchmark harness drive
both frameworks with, and the fallback if LiteLLM proves unreliable with the chosen model
(`AdkOptions.backend="direct"`). Whether LiteLLM tool calling is reliable with the 2B model is not
measured here: no model server was available.

## What ADK provides and what the shared harness provides

| Concern | ADK 2.x | Shared harness (`agent_core`, Phase 8) |
|---|---|---|
| Orchestration | graph `Workflow`, agents, dynamic nodes, routes | none |
| Tool calling loop | yes, with schema derived from Python signatures | tools, argument models, SQL guard |
| Structured output | `output_schema` validation | repair loop, router fallback |
| Persistence | `DatabaseSessionService` | conversation and run tables (Phase 7) |
| Human in the loop | `RequestInput`, tool confirmation | admin only rule, sanitized SQL |
| Evaluation | `adk eval` with tool trajectory and response metrics, `adk web` | numeric answers within tolerance, routing, guards, injection probes, confidence intervals |
| Tracing | events with node paths, usage metadata | normalization to `TraceEvent`, metrics |
| Guards | callbacks (hooks only) | the guard code |
| Metrics (latency, tokens per step, retries, fallbacks) | usage metadata and timestamps only | `summarize_events` |

`adk eval` and `adk web` load the workflow as the root agent (checked by a test). The evalset
(`make adk-evalset`) holds the dev split questions with the tool calls a correct run makes. `adk eval`
itself was not run: it needs a model server. Its built-in metrics compare tool calls and text; the
numeric checks stay with the shared harness.

## Findings (input to the comparison report)

1. **String instructions are templated.** `{name}` in an instruction is replaced from session state
   and a missing key raises `KeyError`, so a prompt that contains a JSON schema fails. A callable
   instruction bypasses it.
2. **A node that calls `ctx.run_node` needs `rerun_on_resume=True`**, or ADK raises at run time.
3. **A failed child node raises `DynamicNodeFailError`** and the original error (a timeout, a
   validation error) is in its `.error`; code that classifies failures has to unwrap it.
4. **There is no node level error handler.** Fallbacks are `try/except` around `ctx.run_node`;
   `timeout` and `RetryConfig` are node properties. A node that fails outside such a block fails the
   run. LangGraph has handler nodes, retry policies and timeouts as graph configuration.
5. **A static `JoinNode` waits for every predecessor.** With a branch that was not triggered the join
   never fires and the workflow ends without a result, silently. A variable fan out has to be
   dynamic (`ctx.run_node`, as ADK's own parallel worker does).
6. **`output_schema` validates but does not repair.** With LiteLLM it is sent as a strict
   `json_schema` response format; whether a local server honors it is untested here (the stub server accepts it).
7. **LiteLLM needs `mcp` for requests with tools**, and pins matter (compromised releases).
8. **`require_confirmation` shows the approver the model's arguments.** To show the sanitized SQL the
   gate is written in `before_tool_callback` with `request_confirmation(payload=...)`; on resume ADK
   runs the callback again with the answer in `tool_context.tool_confirmation`.
9. **Sessions are scoped by user id.** A second identity with the same session id silently gets its
   own session. This is isolation, but there is no error to detect the collision.
10. **Per node metrics are not built in.** Token counts come from `usage_metadata` (ADK logs a warning
    when a model reports none), durations from event timestamps; the adapter adds exact latency.
11. **A resume of `RequestInput` logs "Dropping function responses with no matching function call"**
    for the answer part; the run continues correctly.
12. **`adk web` and `adk eval` run without an entry point** that sets state, so identity needs an
    explicit default there.
13. **Mode B differs from the LangGraph one.** The coordinator queues delegations through tools and
    does not see the workers' results (they run afterwards, in parallel).

## Tests

`packages/agents_adk/tests` (no database): message and tool conversion, the adapter, ADK's LiteLlm
against a stub server, event normalization, workflow structure, offline paths, the evalset, the
loader, the LiteLLM version guard. `tests/agent/test_adk.py` (test warehouse, stand-in models): the
dev split with answers identical to the reference pipeline, parallel workers, trace normalization,
guards, seller scope, conversation privacy, failure injection (invalid supervisor output and repair,
supervisor timeout, crashed worker, slow tool, no tool call, invalid tool arguments, step cap,
guarded SQL, dangerous SQL), clarification and approval interrupts, Mode B, concurrency.
`tests/agent/test_adk_postgres.py`: tables in schema `adk`, resume through another engine, approval
across a restart, no identity in stored state.

The stand-in models check the orchestration, not the quality of a real model: how well a 2B model
makes native tool calls is what the benchmark measures (Phase 8).
