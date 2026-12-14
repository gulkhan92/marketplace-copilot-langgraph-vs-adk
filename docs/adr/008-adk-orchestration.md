# ADR 008: Google ADK orchestration decisions and deviations from the plan

Status: accepted (Phase 6)

## Context

The plan describes the ADK implementation with a static graph: a function node, an agent node with
`output_schema`, a routing node, parallel worker agent nodes, a join node, a compose agent node and a
verify node. The pinned ADK (2.16.1) was read first (workflow, agents, events, sessions, models,
tools), as the plan requires. Deviations and their reasons follow.

## Decisions

1. **Variable fan out is dynamic.** A static `JoinNode` waits for all its predecessors, so with only
   some worker branches triggered it never fires (confirmed by a probe: the workflow ends silently).
   `dispatch` is a `BaseNode` that starts one worker agent per task with `ctx.run_node`, as ADK's own
   parallel worker does, and returns the results. It has `rerun_on_resume=True`, so a pause for
   approval inside a worker resumes it and replays the workers that had finished.
2. **`understand` is a node that runs the supervisor agent**, not the agent node itself. ADK has no
   node level error handler and no repair loop, and the plan needs both (repair, then the embedding
   router). The agent keeps `output_schema=SupervisorPlan`; the node adds the repair and fallback
   code. A timed out supervisor is not asked again.
3. **Workers use native tool calling.** The plan says tool calling workers with at most four tools and
   the model chooses the tool. The LangGraph workers generate a metric spec as JSON in an explicit
   loop; this is the deliberate difference between the idiomatic styles of the two frameworks and is
   measured, not equalized. Each ADK worker that ends without a result falls back to the shared
   worker logic, and the fallback is counted (`native_tool_loop:<worker>`).
4. **Tool results go through session state.** Tools store their structured result under a key of the
   run and task. State is event sourced, so the result survives a pause and a resume in another
   process, which an in memory side channel does not.
5. **SQL approval is a gate in `before_tool_callback`**, not `require_confirmation=True`, because the
   latter shows the approver the statement as the model wrote it. The gate shows the sanitized
   statement and never offers one the SQL guard rejected.
6. **Identity is `temp:identity` plus the session key.** `temp:` is never stored; sessions are keyed by
   the principal. `adk web` and `adk eval` get an explicit default identity in their own module only.
7. **The trace comes from events only.** Nodes attach the shared trace to `custom_metadata`; model
   and tool events are derived from ADK events. The final `RunResult` is rebuilt from the stored
   session, which makes a resumed run report its whole trace.
8. **Mode B is a coordinator agent with delegation tools** (queue, then run in parallel), the "agent as
   tool" idea reduced to what keeps structured results. It does not see the workers' results.
9. **LiteLLM is the default model path, with a thin adapter as fallback.** Both are implemented and
   tested against stand-in models and a stub OpenAI compatible server. Reliability with the real 2B
   model is unmeasured.
10. **Session tables in schema `adk`** through `search_path` in `connect_args`, created by
    `prepare_tables` (run by `make adk-setup`), owned by `app_user`.

## Consequences

- The two adapters differ in worker strategy on purpose; Phase 8 reports the effect and the
  fallback rates.
- Retries and failed attempts of ADK nodes are visible only when the node records them itself.
- A conversation id collision between identities creates a second session rather than an error.
- Not done here: running `adk eval` (needs a model server) and measuring LiteLLM tool calling with
  the real model.
