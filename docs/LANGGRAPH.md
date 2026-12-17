# LangGraph implementation

Package: `packages/agents_langgraph`. It contains orchestration only. The guards, tools, prompts,
composer and verifier are the ones in `agent_core` (see `docs/AGENT_CORE.md`), so a comparison with
the other framework isolates the orchestration layer. Pinned: `langgraph` 1.2.x,
`langgraph-checkpoint-postgres` 3.x.

```python
copilot = LangGraphCopilot(pipeline, checkpointer=saver)  # saver is optional
async for event in copilot.astream("question", ctx, thread_id=conversation_id):
    ...
result = await copilot.arun("question", ctx, mode="A")  # same RunResult as agent_core
```

`make lg-ask Q="What was GMV in 2017?"` runs one question and prints the normalized trace.
`make lg-setup` creates the checkpoint tables (it also runs at the end of `make db-migrate`).

## Graph

```mermaid
flowchart TD
    S([start]) --> G[guardrail]
    G -->|blocked| E([end])
    G -->|mode A| U[understand]
    G -->|mode B| D[dynamic_supervisor]
    U -->|answer: one Send per task| W
    U -->|refuse| R[refuse] --> E
    U -->|clarify| C[clarify]
    C -->|reply via interrupt| G
    C -->|no reply| E
    subgraph W[worker subgraphs]
        A[analytics] ~~~ V[reviews] ~~~ F[forecast]
    end
    D -->|delegates in a bounded loop| AG
    D -->|no delegation: router plan| R
    D -->|no delegation: router plan| C
    W --> AG[aggregate] --> CO[compose] --> VE[verify] --> E
```

- **State** (`state.py`): `GraphState` holds the identity, the conversation `messages`, the plan,
  the worker results (list channel, reducer `operator.add`), the draft and final answer, and the
  `trace` (reducer `add_trace`, which renumbers `seq` so parallel branches stay contiguous). Every
  value is plain JSON, so the checkpointer needs no custom serializer and any process can read a
  checkpoint.
- **Workers** (`workers.py`) are compiled subgraphs with their own private state. Only `results` and
  `trace` share a name with the parent state, so only they flow back. Analytics is a bounded loop:
  `propose` (model call plus tool), up to 2 `repair` rounds, then guarded SQL (`sql_draft`, at most
  2 attempts, `sql_approval`, `sql_run`). Reviews is `retrieve` (3 tools) then `summarize`. Forecast
  is one tool. No worker has more than 4 tools.
- **Mode B** (`dynamic_supervisor`): the supervisor model is given three handoff tools
  (`delegate_analytics`, `delegate_reviews`, `delegate_forecast`) and decides which workers to call,
  in at most 4 model turns and 3 delegations. Results are fed back to it as tool messages. Unknown
  tools and bad arguments are recorded and ignored. With no delegation the router plans, as in
  Mode A. The same compose and verify nodes follow, so the two modes differ only in who plans.

## LangGraph 1.2 features, and why each is used

| Feature | Where | Why |
|---|---|---|
| `add_node(timeout=TimeoutPolicy(run_timeout=...))` | every model and worker node | A hung model call must not hang a run. Timeouts use asyncio cancellation, so blocking agent_core calls run in `asyncio.to_thread` (`common.blocking`); the node is cancelled while the thread finishes on its own, and the database statement timeout bounds what it can do. |
| `add_node(retry_policy=RetryPolicy(retry_on=...))` | worker nodes | Retries only `psycopg.OperationalError`. Model failures are not retried by the graph: the client retries transport errors and `generate_validated` repairs bad output. |
| `add_node(error_handler=...)` | `understand`, workers, `compose`, `verify` | `understand`: embedding router plan. Workers: the failed worker becomes an error result and the run continues with the others. `compose` and `verify`: the safe answer. |
| `Send` | `route` | One worker run per task in the plan, in parallel. Two analytics tasks run as two parallel subgraph invocations. |
| `interrupt()` and `Command(resume=...)` | `clarify`, `sql_approval` | A clarification question and the approval of free-form SQL pause the run in a checkpoint until a person replies. |
| `Command(goto=...)` | `clarify`, `sql_approval`, `dynamic_supervisor` | Routing decided inside a node. |
| Subgraphs | `analytics`, `reviews`, `forecast` | Each worker has its own bounded loop and private state. |
| Stream modes `updates`, `custom`, `values` (`version="v2"`) | `runner._drive` | `updates` carries each node's trace events, `custom` carries `step_started` progress events written with `get_stream_writer()`, `values` gives the final state without a second call. |
| `AsyncPostgresSaver` | `checkpoint.py` | Durable state in schema `lg`, thread id equals conversation id. |

### Human in the loop

- **Clarification.** With `interactive=True`, a `clarify` plan pauses the run with
  `{"type": "clarification", "question": ...}`. The reply is appended to the question and the run
  restarts at the guardrail, so the reply is checked like any input. One round only.
- **SQL approval.** With `require_sql_approval=True`, free-form SQL (the fallback when the metric
  spec fails) is checked by the SQL guard first, then the run pauses with the sanitized statement.
  A statement the guard rejects is never offered for approval. Only an admin can approve
  (`aresume(thread, True, owner_ctx, approver=admin_ctx)`); the data scope stays the owner's. In
  Mode B, where workers run inline and have no interrupt point, free-form SQL is disabled instead
  of running unapproved.
- Both are off by default so batch runs and benchmarks never wait for a person. A caller overrides
  them per run (`astream(..., interactive=True)`).

## Identity

`ctx_from_config` reads the identity from `config["configurable"]["identity"]`, which only
`LangGraphCopilot` sets. The input of a run cannot carry an identity: the guardrail copies the one
from the config into the state, and every node that receives a copy (state or a `Send` payload)
checks it against the config and raises `IdentityError` on a mismatch. A thread belongs to the
identity that created it: starting, resuming or reading history under another identity raises
`IdentityError`. Tools receive the `RunContext` and apply it as database scope (read-only
transaction, Row Level Security), as in `agent_core`.

## Persistence

`checkpoint.open_checkpointer` builds an `AsyncConnectionPool` whose connections have
`autocommit=True`, `row_factory=dict_row`, `prepare_threshold=0` and `search_path=lg,public`, as the
checkpointer requires, and wraps it in `AsyncPostgresSaver`. `setup()` runs once through
`make lg-setup` (idempotent). The runtime role is `app_user`, which has `CREATE` on schema `lg`
(`0006_grants.sql`); `app_full` inherits access. The tests show a run pausing in one pool and graph
instance and resuming in another, which is what an API restart looks like.

Checkpoints contain the question, plan, worker result rows and the answer of the owner's scope.
The `lg` schema has no Row Level Security, so access control is the identity check above; the API
(Phase 7) must pass the authenticated identity and never expose thread ids across users.

## Trace

Nodes record `TraceEvent`s with the same recorder as the reference pipeline and return them in the
`trace` channel, stamped with the graph node in `detail.node`. `trace.StreamNormalizer` turns the
`updates` stream into the same events live, numbered in arrival order, and `custom` events into
`progress` events. `RunResult.trace` is the checkpointed trace, and `RunResult.metrics` is computed
from it by `agent_core.recorder.summarize_events`, so both frameworks report metrics from the same
events. A test checks that the streamed and the final traces agree.

## Findings (input to the comparison report)

1. **An error handler's `Command` does not run the node's conditional edges.** Conditional edges are
   not followed after a handler, and a static edge is not reliably followed for a `Send` task either
   (finding 8, found in Phase 8). `understand_error` therefore computes its own
   `goto` with the same `route` function.
2. **Events of a failed node attempt are lost.** A node returns its trace only on success, so the
   model calls of a timed out or retried attempt do not appear in the trace or in the token counts.
   Retries by `RetryPolicy` are invisible in the state. Nodes catch the expected failure (`LLMError`)
   themselves to keep their events and leave the handler for timeouts and crashes.
3. **Timeouts are cooperative.** They only fire at an `await`. Blocking code needs a thread, and the
   thread keeps running after the node is cancelled.
4. **Subgraph state keys.** A key with the same name in a subgraph and its parent flows back to the
   parent. Parallel `Send` workers writing the same last-value key fail with an
   `InvalidUpdateError`, so worker state uses private key names (`wplan`, `wctx`, `wmsgs`).
5. **Reusing a thread across turns accumulates reducer channels.** `results` and `trace` must be
   reset at the start of each run, which the guardrail does with `Overwrite`.
6. **`interrupt()` re-executes the node from its first line on resume**, so the code before it must
   be idempotent.
7. **Checkpoint serialization is simple when the state is JSON.** Keeping Pydantic objects out of the
   state avoided serializer allow-lists entirely, at the cost of `model_dump` and `model_validate`
   calls at every node boundary.
8. **A worker's error handler must name its next node.** With a single `Send` task, a handler that
   returned only an update ended the run with no answer (the adapter then raised a validation error
   building the result), because the node's own outgoing edge is not followed after a handler.
   The benchmark fault suite found it (a crashed reviews worker on a reviews only question); with
   two workers the other branch triggered `aggregate`, which hid it. The handler now returns
   `goto="aggregate"`, and a regression test covers the single worker case.

## Tests

`packages/agents_langgraph/tests` (no database): reducers, normalizer, identity checks, graph
structure, paths that never reach the database. `tests/agent/test_langgraph.py` (test warehouse,
stand-in models): the dev split end to end with answers identical to the reference pipeline,
parallel fan-out and join, stream and trace normalization, guards, seller scope, thread ownership,
failure injection (invalid supervisor output, supervisor timeout, worker crash, slow tool,
transient database error, failing compose, repair loop, guarded SQL fallback, dangerous SQL),
clarification and approval interrupts, Mode B, concurrent runs.
`tests/agent/test_langgraph_postgres.py`: checkpoint tables in schema `lg`, resume after a restart,
approval across a restart, JSON-only checkpoints.

The stand-in models check the orchestration, not the quality of a real model. Results of the real
model on the dev split depend on the bake-off (`docs/BAKEOFF.md`).
