"""The two framework implementations behind one interface. They are built on first use, because
loading the model client, the checkpointer pool or the ADK session service is slow and a deployment
may use only one of them. Tests inject their own factories."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from contextlib import AsyncExitStack
from typing import Any

from .models import FRAMEWORKS

Factory = Callable[[AsyncExitStack], Awaitable[Any]]


class UnknownFrameworkError(ValueError):
    pass


async def _shared_pipeline(settings: Any) -> Any:
    from agent_core.pipeline import build_default_pipeline

    return await asyncio.to_thread(build_default_pipeline, settings)


async def build_langgraph(stack: AsyncExitStack) -> Any:
    from agent_core.config import AgentSettings
    from agents_langgraph import LangGraphCopilot
    from agents_langgraph.checkpoint import open_checkpointer

    settings = AgentSettings()
    pipeline = await _shared_pipeline(settings)
    saver = await stack.enter_async_context(open_checkpointer(settings))
    return LangGraphCopilot(pipeline, checkpointer=saver)


async def build_adk(stack: AsyncExitStack) -> Any:
    from agent_core.config import AgentSettings
    from agents_adk import AdkCopilot
    from agents_adk.models import build_litellm
    from agents_adk.session import make_session_service

    settings = AgentSettings()
    pipeline = await _shared_pipeline(settings)
    service = make_session_service(settings)
    stack.push_async_callback(service.close)
    return AdkCopilot(pipeline, model=build_litellm(settings), session_service=service)


DEFAULT_FACTORIES: dict[str, Factory] = {"langgraph": build_langgraph, "adk": build_adk}


class CopilotEngines:
    def __init__(
        self, factories: dict[str, Factory] | None = None, model_name: str | None = None
    ) -> None:
        self._factories = factories or DEFAULT_FACTORIES
        self._engines: dict[str, Any] = {}
        self._stack = AsyncExitStack()
        self._lock = asyncio.Lock()
        self._model_name = model_name

    @property
    def model_name(self) -> str:
        if self._model_name is None:
            from agent_core.config import AgentSettings

            self._model_name = AgentSettings().llm_model
        return self._model_name

    def available(self) -> list[str]:
        return [f for f in FRAMEWORKS if f in self._factories]

    async def get(self, framework: str) -> Any:
        if framework not in self._factories:
            raise UnknownFrameworkError(framework)
        async with self._lock:
            if framework not in self._engines:
                self._engines[framework] = await self._factories[framework](self._stack)
            return self._engines[framework]

    async def aclose(self) -> None:
        await self._stack.aclose()
