"""Entry point for `adk web` and `adk eval`:

    adk web packages/agents_adk/adk_apps
    adk eval packages/agents_adk/adk_apps/marketplace_copilot docs/benchmarks/adk.evalset.json \
        --config_file_path packages/agents_adk/adk_apps/marketplace_copilot/test_config.json

It builds the Mode A workflow against the local model server (ADK's LiteLlm). These tools run the
workflow without the trusted entry point that sets the caller identity, so this module gives the
workflow a default analyst identity. No deployment imports this module."""

from __future__ import annotations

from agent_core.config import AgentSettings
from agent_core.pipeline import build_default_pipeline
from agents_adk.models import build_litellm
from agents_adk.settings import AdkOptions
from agents_adk.workflow import build_workflow

_settings = AgentSettings()
_options = AdkOptions(
    default_identity={"role": "analyst", "user_id": "adk-tools", "run_id": "adk-tools"}
)
root_agent = build_workflow(build_default_pipeline(_settings), build_litellm(_settings), _options)
