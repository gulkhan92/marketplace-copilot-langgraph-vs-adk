"""Answers a question through the ADK adapter and prints the normalized trace.

python -m agents_adk "question" --role analyst --mode A --stream"""

from __future__ import annotations

import argparse
import asyncio
import sys

from agent_core.config import AgentSettings
from agent_core.pipeline import build_default_pipeline
from agent_core.schemas import RunContext

from .models import build_model
from .runner import AdkCopilot
from .session import make_session_service
from .settings import AdkOptions


async def _run(args: argparse.Namespace) -> int:
    settings = AgentSettings()
    pipeline = build_default_pipeline(settings)
    options = AdkOptions(
        interactive=args.interactive, require_sql_approval=args.approve_sql, backend=args.backend
    )
    service = make_session_service(settings) if args.persist else None
    try:
        copilot = AdkCopilot(
            pipeline,
            model=build_model(None, settings, args.backend),
            session_service=service,
            options=options,
        )
        ctx = RunContext(role=args.role, seller_id=args.seller_id)
        async for event in copilot.astream(
            args.question, ctx, thread_id=args.thread_id, mode=args.mode
        ):
            if event["type"] == "trace" and args.stream:
                e = event["event"]
                print(
                    f"  [{e.seq:>3}] {e.type:<8} {e.name:<28} {e.duration_ms:>8.1f} ms",
                    file=sys.stderr,
                )
            elif event["type"] == "progress" and args.stream:
                print(f"  ... {event['event']} {event.get('node', '')}", file=sys.stderr)
            elif event["type"] == "interrupt":
                print("waiting for input:", event["payload"], file=sys.stderr)
            elif event["type"] == "final":
                result = event["result"]
                print(result.answer.markdown)
                print(
                    f"\n[{result.plan_source}; thread {result.extras['thread_id']}; "
                    f"{result.metrics['llm_calls']} model calls, {result.metrics['tool_calls']} "
                    f"tool calls, {result.metrics['total_ms']} ms]"
                )
    finally:
        if service is not None:
            await service.close()
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("question")
    parser.add_argument("--role", default="analyst", choices=["admin", "analyst", "seller"])
    parser.add_argument("--seller-id")
    parser.add_argument("--mode", default="A", choices=["A", "B"])
    parser.add_argument("--thread-id")
    parser.add_argument("--backend", default="litellm", choices=["litellm", "direct"])
    parser.add_argument("--stream", action="store_true", help="print trace events as they happen")
    parser.add_argument(
        "--persist", action="store_true", help="store sessions in Postgres (schema adk)"
    )
    parser.add_argument("--interactive", action="store_true", help="allow a clarification question")
    parser.add_argument("--approve-sql", action="store_true", help="pause for SQL approval")
    return asyncio.run(_run(parser.parse_args(argv)))


if __name__ == "__main__":
    sys.exit(main())
