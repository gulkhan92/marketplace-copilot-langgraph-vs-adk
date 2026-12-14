"""Google ADK implementation of the marketplace copilot. It contains orchestration only: the
workflow graph, agents, callbacks, sessions and event normalization. Guards, tools, prompts and
composition come from agent_core, so the comparison with the other framework isolates the
orchestration layer."""

from .runner import AdkCopilot
from .settings import AdkOptions

__all__ = ["AdkCopilot", "AdkOptions"]
