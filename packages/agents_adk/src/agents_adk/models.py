"""Model wiring.

`build_litellm` is the plan default: ADK's LiteLlm pointed at the local OpenAI compatible server
(`openai/<name>` with `api_base`). `ChatModelLlm` is the thin custom adapter: an ADK `BaseLlm` over
any agent_core `ChatModel` (the OpenAI SDK client, or a scripted stand-in in tests). It converts
ADK requests to OpenAI chat messages and tool definitions and converts the reply back, so the
same stand-in models drive both frameworks."""

from __future__ import annotations

import asyncio
import json
import uuid
from collections.abc import AsyncGenerator
from typing import Any

from agent_core.config import AgentSettings
from agent_core.llm import ChatModel
from google.adk.models.base_llm import BaseLlm
from google.adk.models.llm_request import LlmRequest
from google.adk.models.llm_response import LlmResponse
from google.genai import types
from pydantic import ConfigDict


def build_litellm(settings: AgentSettings):
    """ADK's LiteLlm against the local server. LiteLLM is imported lazily: it is a heavy import
    and only this path needs it."""
    from google.adk.models.lite_llm import LiteLlm

    return LiteLlm(
        model=f"openai/{settings.llm_model}",
        api_base=settings.llm_base_url,
        api_key=settings.llm_api_key,
        temperature=0.0,
        seed=settings.llm_seed,
        timeout=settings.llm_timeout_seconds,
        extra_body={"chat_template_kwargs": {"enable_thinking": settings.llm_thinking}},
    )


def _schema_of(declaration: types.FunctionDeclaration) -> dict[str, Any]:
    if declaration.parameters_json_schema:
        schema = dict(declaration.parameters_json_schema)
    elif declaration.parameters:
        schema = declaration.parameters.model_dump(exclude_none=True, mode="json")
    else:
        schema = {"type": "object", "properties": {}}
    schema.pop("title", None)
    return schema


def tools_of(request: LlmRequest) -> list[dict[str, Any]]:
    tools = []
    for tool in request.config.tools or []:
        for decl in getattr(tool, "function_declarations", None) or []:
            tools.append(
                {
                    "type": "function",
                    "function": {
                        "name": decl.name,
                        "description": decl.description or decl.name,
                        "parameters": _schema_of(decl),
                    },
                }
            )
    return tools


def _text_of(instruction: Any) -> str:
    if instruction is None:
        return ""
    if isinstance(instruction, str):
        return instruction
    parts = getattr(instruction, "parts", None) or []
    return "\n".join(p.text for p in parts if getattr(p, "text", None))


def messages_of(request: LlmRequest) -> list[dict[str, Any]]:
    """ADK contents to OpenAI chat messages. Function calls become assistant tool_calls and
    function responses become tool messages, matched by call id."""
    messages: list[dict[str, Any]] = []
    system = _text_of(request.config.system_instruction)
    if system:
        messages.append({"role": "system", "content": system})
    for content in request.contents:
        texts = [p.text for p in content.parts or [] if p.text and not getattr(p, "thought", False)]
        calls = [p.function_call for p in content.parts or [] if p.function_call]
        responses = [p.function_response for p in content.parts or [] if p.function_response]
        if calls:
            messages.append(
                {
                    "role": "assistant",
                    "content": "\n".join(texts),
                    "tool_calls": [
                        {
                            "id": c.id or f"call_{n}",
                            "type": "function",
                            "function": {"name": c.name, "arguments": json.dumps(c.args or {})},
                        }
                        for n, c in enumerate(calls)
                    ],
                }
            )
        elif responses:
            for r in responses:
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": r.id or "call_0",
                        "content": json.dumps(r.response or {}, default=str),
                    }
                )
        elif texts:
            role = "assistant" if content.role == "model" else "user"
            messages.append({"role": role, "content": "\n".join(texts)})
    return messages


class ChatModelLlm(BaseLlm):
    """An ADK model backed by an agent_core ChatModel."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    model: str = "chat-model"
    chat_model: Any = None  # a ChatModel; typed Any because pydantic cannot validate protocols
    max_tokens: int = 700
    thinking: bool | None = None

    @classmethod
    def supported_models(cls) -> list[str]:
        return []

    @property
    def capabilities(self):
        from google.adk.models._capabilities import LlmCapabilities

        return LlmCapabilities(output_schema_and_tools=False)

    @classmethod
    def wrap(cls, chat_model: ChatModel, **kwargs: Any) -> ChatModelLlm:
        return cls(
            model=getattr(chat_model, "model", "chat-model"), chat_model=chat_model, **kwargs
        )

    async def generate_content_async(
        self, llm_request: LlmRequest, stream: bool = False
    ) -> AsyncGenerator[LlmResponse, None]:
        messages = messages_of(llm_request)
        tools = tools_of(llm_request)
        config = llm_request.config
        wants_json = bool(
            getattr(config, "response_schema", None)
            or getattr(config, "response_json_schema", None)
            or config.response_mime_type == "application/json"
        )
        response = await asyncio.to_thread(
            self.chat_model.chat,
            messages,
            max_tokens=self.max_tokens,
            tools=tools or None,
            thinking=self.thinking,
            json_output=wants_json and not tools,
        )
        parts: list[types.Part] = []
        if response.text:
            parts.append(types.Part(text=response.text))
        for call in response.tool_calls:
            try:
                args = call.parsed()
            except ValueError:
                args = {"_invalid_arguments": call.arguments[:200]}
            parts.append(
                types.Part(
                    function_call=types.FunctionCall(
                        id=f"call_{uuid.uuid4().hex[:12]}", name=call.name, args=args
                    )
                )
            )
        if not parts:
            parts.append(types.Part(text=""))
        yield LlmResponse(
            content=types.Content(role="model", parts=parts),
            usage_metadata=types.GenerateContentResponseUsageMetadata(
                prompt_token_count=response.tokens_in,
                candidates_token_count=response.tokens_out,
                total_token_count=response.tokens_in + response.tokens_out,
            ),
            custom_metadata={"latency_ms": round(response.latency_ms, 2)},
        )


def build_model(chat_model: ChatModel | None, settings: AgentSettings, backend: str = "litellm"):
    """The model object for the agents. A given `chat_model` (tests, the benchmark harness)
    always goes through the thin adapter; without one, `backend` chooses between ADK's LiteLlm
    and the adapter over the OpenAI SDK client."""
    if chat_model is not None:
        return ChatModelLlm.wrap(chat_model)
    if backend == "litellm":
        return build_litellm(settings)
    from agent_core.llm import LLMClient

    return ChatModelLlm.wrap(LLMClient(settings))
