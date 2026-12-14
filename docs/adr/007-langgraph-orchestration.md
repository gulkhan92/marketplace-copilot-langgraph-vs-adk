# ADR 007: LangGraph orchestration decisions

Status: accepted (Phase 5)

## Context

The LangGraph implementation must use the framework's own orchestration features while sharing the
guards, tools, prompts, composer and verifier with the other framework, so that the comparison
measures orchestration and not the logic around it.

## Decisions

1. **Orchestration in the framework, behavior in agent_core.** Nodes call step functions of
   `AgentPipeline` (`plan_with_llm`, `analytics_attempt`, `reviews_retrieve`, `compose_draft`,
   `verify_final`, ...). The reference pipeline is built from the same functions, which is why the
   graph reproduces its answers exactly with a deterministic model.
2. **JSON-only state.** Every state value is a dict, list or primitive. The Postgres checkpointer
   needs no custom serialization, checkpoints are readable by any process, and the node boundary is
   explicit.
3. **Identity in `config["configurable"]`, never in state or input.** Copies are verified against it.
   A thread is private to its owner. Approval of SQL is a separate authority (`approver`) from the
   data scope (`identity`).
4. **Worker subgraphs with private keys** and bounded loops, instead of the prebuilt ReAct agent. The
   loops are explicit (repair rounds, SQL attempts), which keeps tool calls per worker bounded and
   the trace the same as the reference pipeline's.
5. **Handlers for what a node cannot handle itself.** Expected failures are caught in the node so
   its events are kept. Timeouts and crashes go to node error handlers, which degrade instead of
   failing the run.
6. **Interrupts are opt-in** (`interactive`, `require_sql_approval`), so a benchmark never blocks.
7. **Mode B shares the workers and the compose and verify nodes.** Only the planning differs, and a
   run with no delegation falls back to the router.
8. **Schema `lg` is set up by a command, not by Alembic.** `setup()` belongs to the checkpointer
   library and tracks its own migrations; `make db-migrate` runs it after Alembic. The runtime role
   `app_user` owns the tables.

## Consequences

- Retries and failed attempts are not visible in the trace (finding 2 in `docs/LANGGRAPH.md`).
- Boundary conversions (`model_dump`, `model_validate`) add a small cost per node.
- Mode B workers run inline, so they have no interrupt point.
