"""Run options of the ADK adapter. Defaults suit a non-interactive benchmark run."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class AdkOptions:
    interactive: bool = False  # ask a clarification question (RequestInput)
    require_sql_approval: bool = False  # tool confirmation before free-form SQL runs
    # Per node wall-clock limits in seconds (BaseNode.timeout).
    timeouts: dict[str, float] = field(
        default_factory=lambda: {
            "understand_call": 120.0,
            "worker": 180.0,
            "compose": 60.0,
        }
    )
    retry_attempts: int = 2  # RetryConfig.max_attempts of the tool-running nodes
    retry_initial_delay: float = 0.2
    understand_repairs: int = 2  # re-asks after an invalid plan, as in agent_core
    max_worker_model_calls: int = 4  # step cap of a worker's tool-calling loop
    max_delegations: int = 3  # Mode B
    max_supervisor_steps: int = 4  # Mode B
    # Model backend: "litellm" (ADK's LiteLlm, the plan default) or "direct" (a thin adapter over
    # the OpenAI SDK, the documented fallback).
    backend: str = "litellm"
    # Identity used when the session carries none. Only the `adk web` and `adk eval` entry points
    # set it, because those tools run the workflow without the trusted entry point. A deployment
    # leaves it None, and a run without an identity then fails.
    default_identity: dict | None = None
