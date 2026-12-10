# ADR 006: Language model selection

Status: provisional (the bake-off in `docs/BAKEOFF.md` has not been run)

The plan numbers this record 003. That number is taken by the authentication decision, so the
model selection is recorded here.

## Context

The agent layer runs on one local model on Apple Silicon. Small models differ in tool-call
reliability, JSON discipline and speed, and the comparison between LangGraph and Google ADK needs
one model that both frameworks drive well.

## Decision

* Default model: Qwen3.5-2B, 4-bit MLX build, identifier in the single variable `LLM_MODEL`. It was
  chosen in the plan for the strongest documented tool-calling results in the 2B class and a
  documented tool parser. This is a starting point, not a result of this project's measurements.
* Selection method: the bake-off harness (`agent_core.bakeoff`) on the dev split, with thinking
  mode off and on, scored deterministically (route, plan validity, structured-query validity, value
  accuracy, tool-call validity, verified composition) together with throughput and memory.
* Thinking mode is off for routing and tool calls. The composer may use it through a flag.

## Consequences

* The default must be confirmed or replaced after the bake-off is run on the real golden set. The
  table goes in `docs/BAKEOFF.md`, and this record changes from provisional to accepted.
* Nothing in the code depends on the model name. Switching the model is one environment variable.
* Reliability measures (validation with bounded repair, fallback router, deterministic composition
  and verification) do not depend on which model wins. They keep a weaker model from producing
  unchecked output, at the cost of more retries and fallbacks, which the harness counts.
