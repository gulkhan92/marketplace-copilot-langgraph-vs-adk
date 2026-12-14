"""Run options of the graph. Defaults suit a non-interactive benchmark run."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class GraphOptions:
    # Human in the loop. Both are off by default so batch runs never wait for a person; a caller
    # can override them per run through config["configurable"].
    interactive: bool = False  # ask a clarification question through interrupt()
    require_sql_approval: bool = False  # an admin approves free-form SQL before it runs
    # Per node attempt wall-clock limits in seconds (TimeoutPolicy.run_timeout).
    timeouts: dict[str, float] = field(
        default_factory=lambda: {
            "guardrail": 10.0,
            "understand": 120.0,
            "dynamic_supervisor": 300.0,
            "worker": 180.0,
            "compose": 60.0,
            "verify": 30.0,
        }
    )
    # Retries of a node on transient database errors.
    retry_attempts: int = 2
    retry_initial_interval: float = 0.2
    recursion_limit: int = 40
    # Mode B: the supervisor model decides which workers to call, in at most this many
    # delegations.
    max_delegations: int = 3
    max_supervisor_steps: int = 4
