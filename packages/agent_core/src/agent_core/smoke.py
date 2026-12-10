"""Smoke test of the model server: one chat completion and one tool-calling request, with
latency and tokens per second. Usage: python -m agent_core.smoke"""

from __future__ import annotations

import sys

from .config import AgentSettings
from .llm import LLMClient, LLMError
from .toolspecs import openai_tools


def main() -> int:
    settings = AgentSettings()
    client = LLMClient(settings)
    print(f"Endpoint {settings.llm_base_url}, model {settings.llm_model}")
    try:
        chat = client.chat(
            [{"role": "user", "content": "Reply with the single word: ready"}],
            max_tokens=20,
            stream=True,
            thinking=False,
        )
        tps = f"{chat.tokens_per_second:.1f} tokens/s" if chat.tokens_per_second else "n/a"
        print(
            f"chat: {chat.text!r}, {chat.latency_ms:.0f} ms, first token {chat.ttft_ms or 0:.0f} ms, {chat.tokens_out} tokens out, {tps}"
        )
        call = client.chat(
            [
                {
                    "role": "user",
                    "content": "Find reviews that mention late delivery (search terms in Portuguese).",
                }
            ],
            tools=openai_tools("reviews"),
            max_tokens=200,
            thinking=False,
        )
        if call.tool_calls:
            print(
                f"tool call: {call.tool_calls[0].name}({call.tool_calls[0].arguments}), {call.latency_ms:.0f} ms"
            )
        else:
            print("tool call: none returned (check the tool-call parser of the server)")
            return 1
    except LLMError as exc:
        print(f"FAILED: {exc}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
