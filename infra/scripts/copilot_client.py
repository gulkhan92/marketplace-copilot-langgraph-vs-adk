"""Runs a question through the Copilot API and prints the normalized trace.

    COPILOT_PASSWORD=... python infra/scripts/copilot_client.py --email analyst@example.com \
        --framework adk --mode A "What was GMV in 2017?"
    python infra/scripts/copilot_client.py --email ... --golden gq-004 --framework langgraph
    python infra/scripts/copilot_client.py --email ... --compare --golden gq-004

The script is a plain HTTP client: it logs in, posts to /api/v1/copilot/chat (or /compare),
reads the server sent events and prints each one, then the trace of the run."""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx

REPO_ROOT = Path(__file__).resolve().parents[2]
GOLDEN = REPO_ROOT / "data" / "eval" / "golden.jsonl"


def parse_sse(lines: Iterator[str]) -> Iterator[tuple[str, dict[str, Any]]]:
    """Yields (event name, data) from the lines of a text/event-stream response."""
    name, data = None, []
    for line in lines:
        if line == "":
            if name is not None:
                yield name, json.loads("\n".join(data))
            name, data = None, []
        elif line.startswith("event: "):
            name = line[7:]
        elif line.startswith("data: "):
            data.append(line[6:])


def login(client: httpx.Client, email: str, password: str) -> str:
    response = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    response.raise_for_status()
    return str(response.json()["access_token"])


def golden_question(question_id: str, path: Path | None = None) -> str:
    path = path or GOLDEN
    for line in path.read_text(encoding="utf-8").splitlines():
        item = json.loads(line)
        if item.get("id") == question_id:
            return str(item["question"])
    raise SystemExit(f"{question_id} is not in {path}")


def print_trace(trace: list[dict[str, Any]], out: Any = None) -> None:
    out = out or sys.stdout
    print(
        f"{'seq':>3}  {'type':<8} {'name':<28} {'node':<18} {'ms':>9} {'tok in/out':>11}  ok",
        file=out,
    )
    for t in trace:
        tokens = f"{t['tokens_in']}/{t['tokens_out']}" if t["tokens_in"] or t["tokens_out"] else ""
        print(
            f"{t['seq']:>3}  {t['type']:<8} {t['name']:<28} {str(t['node'] or ''):<18} "
            f"{t['duration_ms']:>9.1f} {tokens:>11}  {'yes' if t['ok'] else 'NO'}",
            file=out,
        )


def run_chat(
    client: httpx.Client, token: str, body: dict[str, Any], out: Any = None
) -> dict[str, Any]:
    """Streams one run, prints every event, returns the collected pieces."""
    out = out or sys.stdout
    collected: dict[str, Any] = {"trace": [], "answer": None, "events": []}
    with client.stream(
        "POST", "/api/v1/copilot/chat", json=body, headers={"Authorization": f"Bearer {token}"}
    ) as response:
        if response.status_code != 200:
            response.read()
            raise SystemExit(f"{response.status_code}: {response.text}")
        for name, data in parse_sse(response.iter_lines()):
            collected["events"].append(name)
            if name == "trace":
                collected["trace"].append(data)
            elif name == "token":
                continue
            elif name == "answer":
                collected["answer"] = data
                print(f"[answer/{data['status']}]\n{data['markdown']}\n", file=out)
            elif name in ("plan", "queued", "error", "needs_input", "run_finished"):
                print(f"[{name}] {json.dumps(data)}", file=out)
            elif name == "run_started":
                collected["run_id"] = data["run_id"]
                print(
                    f"[run_started] {data['framework']} mode {data['mode']} run {data['run_id']}",
                    file=out,
                )
    print_trace(collected["trace"], out)
    return collected


def run_compare(
    client: httpx.Client, token: str, body: dict[str, Any], out: Any = None
) -> dict[str, Any]:
    out = out or sys.stdout
    response = client.post(
        "/api/v1/copilot/compare",
        json=body,
        headers={"Authorization": f"Bearer {token}"},
        timeout=600,
    )
    response.raise_for_status()
    result = response.json()
    print(f"({result['timing_note']})", file=out)
    for run in result["runs"]:
        print(f"\n=== {run['framework']} ({run['status']}) ===", file=out)
        if run["answer"]:
            print(run["answer"]["markdown"], file=out)
        print_trace(run["trace"], out)
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("question", nargs="?")
    parser.add_argument("--base-url", default="http://127.0.0.1:8080")
    parser.add_argument("--email", required=True)
    parser.add_argument(
        "--password-env", default="COPILOT_PASSWORD", help="environment variable with the password"
    )
    parser.add_argument("--framework", default="langgraph", choices=["langgraph", "adk"])
    parser.add_argument("--mode", default="A", choices=["A", "B"])
    parser.add_argument("--golden", help="id of a golden question, instead of the text")
    parser.add_argument(
        "--compare", action="store_true", help="run both frameworks one after the other"
    )
    parser.add_argument("--conversation-id")
    args = parser.parse_args(argv)
    question = golden_question(args.golden) if args.golden else args.question
    if not question:
        parser.error("give a question or --golden")
    password = os.environ.get(args.password_env)
    if not password:
        parser.error(f"set {args.password_env}")
    body: dict[str, Any] = {"message": question, "mode": args.mode}
    if args.conversation_id:
        body["conversation_id"] = args.conversation_id
    with httpx.Client(base_url=args.base_url, timeout=httpx.Timeout(600.0, connect=10.0)) as client:
        token = login(client, args.email, password)
        if args.compare:
            run_compare(client, token, body)
        else:
            run_chat(client, token, {**body, "framework": args.framework})
    return 0


if __name__ == "__main__":
    sys.exit(main())
