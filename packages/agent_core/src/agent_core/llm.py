"""LLM client wrapper for the deterministic parts of the agent core.

It talks to any OpenAI-compatible endpoint (the local MLX server) through the OpenAI SDK, with a
timeout, bounded retries, token accounting, an optional streaming mode that measures the time to
the first token, and a generate-validate-repair loop for structured output. The agent frameworks
use their own model wrappers pointed at the same endpoint."""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from typing import Any, Protocol, TypeVar

from pydantic import BaseModel, ValidationError

from .config import AgentSettings
from .prompt_store import load_prompt
from .recorder import RunRecorder

T = TypeVar("T", bound=BaseModel)
_THINK = re.compile(r"<think>(.*?)</think>", re.DOTALL)
_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.MULTILINE)


class LLMError(RuntimeError):
    """The endpoint failed or returned nothing usable."""


@dataclass
class ToolCall:
    name: str
    arguments: str  # JSON text as produced by the model

    def parsed(self) -> dict[str, Any]:
        value = json.loads(self.arguments or "{}")
        if not isinstance(value, dict):
            raise ValueError("tool arguments must be a JSON object")
        return value


@dataclass
class LLMResponse:
    text: str
    tool_calls: list[ToolCall] = field(default_factory=list)
    tokens_in: int = 0
    tokens_out: int = 0
    latency_ms: float = 0.0
    ttft_ms: float | None = None
    finish_reason: str | None = None
    model: str = ""
    thinking: str = ""

    @property
    def tokens_per_second(self) -> float | None:
        """Generation speed, excluding the time to the first token when it is known."""
        seconds = (self.latency_ms - (self.ttft_ms or 0.0)) / 1000
        return self.tokens_out / seconds if seconds > 0 and self.tokens_out else None


class ChatModel(Protocol):
    """What the pipeline needs from a model. Tests and the bake-off substitute their own."""

    model: str

    def chat(
        self,
        messages: list[dict[str, Any]],
        *,
        max_tokens: int = ...,
        tools: list[dict[str, Any]] | None = ...,
        thinking: bool | None = ...,
        json_output: bool = ...,
        stream: bool = ...,
    ) -> LLMResponse: ...


def strip_thinking(text: str) -> tuple[str, str]:
    """Separates a <think> block from the answer."""
    thoughts = "\n".join(_THINK.findall(text))
    answer = _THINK.sub("", text)
    if "</think>" in answer:  # the opening tag was part of the prompt template
        thoughts, answer = answer.split("</think>", 1)
    return answer.strip(), thoughts.strip()


def estimate_tokens(text: str) -> int:
    return max(1, len(text) // 4)


class LLMClient:
    def __init__(self, settings: AgentSettings | None = None, client: Any = None) -> None:
        self.settings = settings or AgentSettings()
        self.model = self.settings.llm_model
        if client is None:
            from openai import OpenAI

            client = OpenAI(
                base_url=self.settings.llm_base_url,
                api_key=self.settings.llm_api_key,
                timeout=self.settings.llm_timeout_seconds,
                max_retries=self.settings.llm_max_retries,
            )
        self._client = client

    def chat(
        self,
        messages: list[dict[str, Any]],
        *,
        max_tokens: int = 800,
        tools: list[dict[str, Any]] | None = None,
        thinking: bool | None = None,
        json_output: bool = False,
        stream: bool = False,
        temperature: float = 0.0,
        seed: int | None = None,
    ) -> LLMResponse:
        think = self.settings.llm_thinking if thinking is None else thinking
        params: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "seed": self.settings.llm_seed if seed is None else seed,
            # Thinking mode is controlled explicitly so benchmarks are comparable.
            "extra_body": {"chat_template_kwargs": {"enable_thinking": think}},
        }
        if tools:
            params["tools"] = tools
            params["tool_choice"] = "auto"
        if json_output and not tools:
            params["response_format"] = {"type": "json_object"}
        started = time.perf_counter()
        try:
            if stream:
                response = self._stream(params, started)
            else:
                completion = self._client.chat.completions.create(**params)
                response = self._from_completion(completion)
        except LLMError:
            raise
        except Exception as exc:
            raise LLMError(f"{type(exc).__name__}: {exc}") from exc
        response.latency_ms = (time.perf_counter() - started) * 1000
        response.model = response.model or self.model
        answer, thoughts = strip_thinking(response.text)
        response.text, response.thinking = answer, thoughts
        if not response.tokens_in:
            response.tokens_in = estimate_tokens(json.dumps(messages))
        if not response.tokens_out:
            response.tokens_out = estimate_tokens(response.text + response.thinking)
        return response

    def _from_completion(self, completion: Any) -> LLMResponse:
        choice = completion.choices[0]
        message = choice.message
        calls = [
            ToolCall(c.function.name, c.function.arguments or "")
            for c in (getattr(message, "tool_calls", None) or [])
        ]
        usage = getattr(completion, "usage", None)
        return LLMResponse(
            text=message.content or "",
            tool_calls=calls,
            tokens_in=getattr(usage, "prompt_tokens", 0) or 0,
            tokens_out=getattr(usage, "completion_tokens", 0) or 0,
            finish_reason=choice.finish_reason,
            model=getattr(completion, "model", "") or "",
        )

    def _stream(self, params: dict[str, Any], started: float) -> LLMResponse:
        chunks: list[str] = []
        calls: dict[int, ToolCall] = {}
        ttft: float | None = None
        usage_in = usage_out = 0
        finish = None
        stream = self._client.chat.completions.create(
            **params, stream=True, stream_options={"include_usage": True}
        )
        for chunk in stream:
            if getattr(chunk, "usage", None):
                usage_in = chunk.usage.prompt_tokens or 0
                usage_out = chunk.usage.completion_tokens or 0
            for choice in chunk.choices or []:
                delta = choice.delta
                if delta.content:
                    if ttft is None:
                        ttft = (time.perf_counter() - started) * 1000
                    chunks.append(delta.content)
                for call in getattr(delta, "tool_calls", None) or []:
                    if ttft is None:
                        ttft = (time.perf_counter() - started) * 1000
                    entry = calls.setdefault(call.index, ToolCall("", ""))
                    if call.function and call.function.name:
                        entry.name += call.function.name
                    if call.function and call.function.arguments:
                        entry.arguments += call.function.arguments
                finish = choice.finish_reason or finish
        return LLMResponse(
            text="".join(chunks),
            tool_calls=[calls[i] for i in sorted(calls)],
            tokens_in=usage_in,
            tokens_out=usage_out,
            ttft_ms=ttft,
            finish_reason=finish,
        )


def extract_json(text: str) -> Any:
    """Parses the first JSON object or array in a model reply, ignoring code fences, a think
    block and any text around it."""
    cleaned, _ = strip_thinking(text)
    cleaned = _FENCE.sub("", cleaned.strip())
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        pass
    start = next((i for i, c in enumerate(cleaned) if c in "{["), None)
    if start is None:
        raise ValueError("no JSON found in the reply")
    depth, in_string, escape = 0, False, False
    for i in range(start, len(cleaned)):
        c = cleaned[i]
        if in_string:
            if escape:
                escape = False
            elif c == "\\":
                escape = True
            elif c == '"':
                in_string = False
            continue
        if c == '"':
            in_string = True
        elif c in "{[":
            depth += 1
        elif c in "}]":
            depth -= 1
            if depth == 0:
                return json.loads(cleaned[start : i + 1])
    raise ValueError("the JSON in the reply is incomplete")


def format_validation_error(exc: Exception) -> str:
    if isinstance(exc, ValidationError):
        parts = [
            f"{'.'.join(str(p) for p in e['loc']) or 'root'}: {e['msg']}" for e in exc.errors()[:6]
        ]
        return "; ".join(parts)
    return str(exc)


@dataclass
class Generated:
    value: Any
    attempts: int
    repairs: int
    responses: list[LLMResponse]


def generate_validated(  # noqa: UP047
    llm: ChatModel,
    model_cls: type[T],
    messages: list[dict[str, Any]],
    *,
    recorder: RunRecorder | None = None,
    step: str = "generate",
    repairs: int = 2,
    max_tokens: int = 700,
    thinking: bool | None = None,
) -> Generated:
    """Asks for JSON, validates it with Pydantic and, on failure, appends the validation error
    and asks again, up to `repairs` times. Raises LLMError when no valid output results."""
    convo = list(messages)
    responses: list[LLMResponse] = []
    last_error = "no reply"
    for attempt in range(repairs + 1):
        response = llm.chat(convo, max_tokens=max_tokens, thinking=thinking, json_output=True)
        responses.append(response)
        if recorder:
            recorder.add(
                "llm",
                step,
                duration_ms=response.latency_ms,
                tokens_in=response.tokens_in,
                tokens_out=response.tokens_out,
                attempt=attempt + 1,
            )
            if response.ttft_ms is not None:
                recorder.ttft_ms.append(response.ttft_ms)
        try:
            value = model_cls.model_validate(extract_json(response.text))
            return Generated(value, attempt + 1, attempt, responses)
        except (ValueError, ValidationError) as exc:
            last_error = format_validation_error(exc)
            if recorder:
                recorder.add("error", f"{step}:invalid", ok=False, error=last_error)
            if attempt < repairs:
                if recorder:
                    recorder.retry(step)
                repair = load_prompt("repair").render(errors=last_error)
                convo = [
                    *convo,
                    {"role": "assistant", "content": response.text},
                    {"role": "user", "content": repair},
                ]
    raise LLMError(f"no valid {model_cls.__name__} after {repairs + 1} attempts: {last_error}")
