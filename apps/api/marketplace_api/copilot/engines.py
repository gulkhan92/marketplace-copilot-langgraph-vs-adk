"""The two framework implementations behind one interface. They are built on first use, because
loading the model client, the checkpointer pool or the ADK session service is slow and a deployment
may use only one of them. Tests inject their own factories."""

from __future__ import annotations

import asyncio
import time
import urllib.error
import urllib.request
from collections.abc import Awaitable, Callable
from contextlib import AsyncExitStack
from dataclasses import dataclass
from typing import Any, Literal
from urllib.parse import urlparse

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


@dataclass(frozen=True)
class LlmHealth:
    """Whether the model server answers. `unchecked` means no probe is configured, which is the
    case for the stand-in models of tests and demos."""

    status: Literal["up", "down", "unchecked"]
    detail: str | None = None


Probe = Callable[[float], Awaitable[LlmHealth]]


def _fetch_models(url: str, timeout: float) -> LlmHealth:
    if urlparse(url).scheme not in ("http", "https"):
        return LlmHealth("down", "The model server URL must use http or https.")
    request = urllib.request.Request(url, headers={"Accept": "application/json"})  # noqa: S310
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310
            ok = 200 <= response.status < 300
            return LlmHealth("up" if ok else "down", None if ok else f"HTTP {response.status}")
    except urllib.error.HTTPError as exc:
        # An answer of any kind shows the server is running, even when it refuses the route.
        return LlmHealth("up" if exc.code in (401, 403, 404, 405) else "down", f"HTTP {exc.code}")
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        reason = getattr(exc, "reason", exc)
        return LlmHealth("down", f"The model server is not reachable ({type(reason).__name__}).")


async def probe_model_server(timeout: float) -> LlmHealth:
    """GET <LLM_BASE_URL>/models with a short timeout, off the event loop."""
    from agent_core.config import AgentSettings

    base = AgentSettings().llm_base_url.rstrip("/")
    return await asyncio.to_thread(_fetch_models, f"{base}/models", timeout)


DEFAULT_FACTORIES: dict[str, Factory] = {"langgraph": build_langgraph, "adk": build_adk}


class CopilotEngines:
    def __init__(
        self,
        factories: dict[str, Factory] | None = None,
        model_name: str | None = None,
        probe: Probe | None = None,
    ) -> None:
        # Injected factories mean stand-in models, so there is no real server to probe.
        self._probe = probe if probe is not None else (None if factories else probe_model_server)
        self._health: tuple[float, LlmHealth] | None = None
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

    async def health(self, timeout: float = 2.0, ttl: float = 10.0) -> LlmHealth:
        """The model server status, cached for `ttl` seconds so a busy page does not probe it
        on every request. It never raises."""
        if self._probe is None:
            return LlmHealth("unchecked", "No model server is probed for this configuration.")
        now = time.monotonic()
        if self._health and now - self._health[0] < ttl:
            return self._health[1]
        try:
            result = await self._probe(timeout)
        except Exception as exc:  # noqa: BLE001
            result = LlmHealth("down", f"The probe failed ({type(exc).__name__}).")
        self._health = (now, result)
        return result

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
