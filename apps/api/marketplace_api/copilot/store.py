"""Persistence of conversations, messages, runs, steps and feedback (schema app). These tables
carry no Row Level Security; every query filters by the owner explicitly."""

from __future__ import annotations

import json
import uuid
from typing import Any

from agent_core.schemas import TraceEvent
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


class NotFoundError(Exception):
    """The conversation or run does not exist for this caller. Deliberately the same answer for
    'missing' and 'someone else's', so ids cannot be probed."""


def _iso(value: Any) -> str:
    return value.isoformat() if value is not None else ""


async def get_or_create_conversation(
    session: AsyncSession, user_id: uuid.UUID, conversation_id: uuid.UUID | None, first_message: str
) -> uuid.UUID:
    if conversation_id is None:
        row = (
            await session.execute(
                text(
                    "INSERT INTO app.conversations (user_id, title) VALUES (:u, :t) RETURNING conversation_id"
                ),
                {"u": user_id, "t": first_message[:80]},
            )
        ).first()
        assert row is not None  # noqa: S101
        return row[0]
    found = (
        await session.execute(
            text("SELECT 1 FROM app.conversations WHERE conversation_id = :c AND user_id = :u"),
            {"c": conversation_id, "u": user_id},
        )
    ).first()
    if found is None:
        raise NotFoundError
    return conversation_id


async def add_message(
    session: AsyncSession,
    conversation_id: uuid.UUID,
    role: str,
    content: str,
    payload: dict[str, Any] | None = None,
) -> None:
    await session.execute(
        text(
            "INSERT INTO app.messages (conversation_id, role, content, payload) "
            "VALUES (:c, :r, :content, CAST(:p AS jsonb))"
        ),
        {
            "c": conversation_id,
            "r": role,
            "content": content,
            "p": json.dumps(payload or {}, default=str),
        },
    )


async def create_run(
    session: AsyncSession,
    *,
    run_id: uuid.UUID,
    conversation_id: uuid.UUID,
    user_id: uuid.UUID,
    framework: str,
    mode: str,
    model: str,
    query: str,
    status: str,
) -> None:
    await session.execute(
        text(
            "INSERT INTO app.agent_runs (run_id, conversation_id, user_id, framework, mode, model, status, query) "
            "VALUES (:r, :c, :u, :f, :m, :model, :s, :q)"
        ),
        {
            "r": run_id,
            "c": conversation_id,
            "u": user_id,
            "f": framework,
            "m": mode,
            "model": model,
            "s": status,
            "q": query,
        },
    )


async def set_status(session: AsyncSession, run_id: uuid.UUID, status: str) -> None:
    await session.execute(
        text("UPDATE app.agent_runs SET status = :s WHERE run_id = :r"), {"s": status, "r": run_id}
    )


async def finish_run(
    session: AsyncSession, run_id: uuid.UUID, status: str, metrics: dict[str, Any]
) -> None:
    await session.execute(
        text(
            "UPDATE app.agent_runs SET status = :s, metrics = CAST(:m AS jsonb), finished_at = now() "
            "WHERE run_id = :r"
        ),
        {"s": status, "m": json.dumps(metrics, default=str), "r": run_id},
    )


async def save_steps(session: AsyncSession, run_id: uuid.UUID, trace: list[TraceEvent]) -> None:
    if not trace:
        return
    rows = []
    for e in trace:
        detail = dict(e.detail)
        node = detail.pop("node", None)
        rows.append(
            {
                "r": run_id,
                "seq": e.seq,
                "type": e.type,
                "node": node,
                "payload": json.dumps(
                    {
                        "name": e.name,
                        "ok": e.ok,
                        "tokens_in": e.tokens_in,
                        "tokens_out": e.tokens_out,
                        "detail": detail,
                    },
                    default=str,
                ),
                "d": int(round(e.duration_ms)),
            }
        )
    await session.execute(
        text(
            "INSERT INTO app.agent_steps (run_id, seq, event_type, node, payload, duration_ms) "
            "VALUES (:r, :seq, :type, :node, CAST(:payload AS jsonb), :d)"
        ),
        rows,
    )


async def list_conversations(
    session: AsyncSession, user_id: uuid.UUID, limit: int = 50
) -> list[dict[str, Any]]:
    rows = (
        (
            await session.execute(
                text(
                    "SELECT conversation_id, title, created_at FROM app.conversations "
                    "WHERE user_id = :u ORDER BY created_at DESC LIMIT :n"
                ),
                {"u": user_id, "n": limit},
            )
        )
        .mappings()
        .all()
    )
    return [{**r, "created_at": _iso(r["created_at"])} for r in rows]


async def get_conversation(
    session: AsyncSession, user_id: uuid.UUID, conversation_id: uuid.UUID
) -> dict[str, Any]:
    head = (
        (
            await session.execute(
                text(
                    "SELECT conversation_id, title, created_at FROM app.conversations "
                    "WHERE conversation_id = :c AND user_id = :u"
                ),
                {"c": conversation_id, "u": user_id},
            )
        )
        .mappings()
        .first()
    )
    if head is None:
        raise NotFoundError
    messages = (
        (
            await session.execute(
                text(
                    "SELECT message_id, role, content, payload, created_at FROM app.messages "
                    "WHERE conversation_id = :c ORDER BY created_at, message_id"
                ),
                {"c": conversation_id},
            )
        )
        .mappings()
        .all()
    )
    return {
        **head,
        "created_at": _iso(head["created_at"]),
        "messages": [{**m, "created_at": _iso(m["created_at"])} for m in messages],
    }


async def get_run(
    session: AsyncSession, run_id: uuid.UUID, user_id: uuid.UUID, *, any_owner: bool = False
) -> dict[str, Any]:
    row = (
        (
            await session.execute(
                text(
                    "SELECT run_id, conversation_id, user_id, framework, mode, model, status, query, "
                    "metrics, started_at, finished_at FROM app.agent_runs WHERE run_id = :r"
                ),
                {"r": run_id},
            )
        )
        .mappings()
        .first()
    )
    if row is None or (not any_owner and row["user_id"] != user_id):
        raise NotFoundError
    steps = (
        (
            await session.execute(
                text(
                    "SELECT seq, event_type, node, duration_ms, payload FROM app.agent_steps "
                    "WHERE run_id = :r ORDER BY seq"
                ),
                {"r": run_id},
            )
        )
        .mappings()
        .all()
    )
    return {
        **row,
        "started_at": _iso(row["started_at"]),
        "finished_at": _iso(row["finished_at"]) or None,
        "steps": [dict(s) for s in steps],
    }


async def add_feedback(
    session: AsyncSession, run_id: uuid.UUID, user_id: uuid.UUID, rating: int, reason: str | None
) -> uuid.UUID:
    owned = (
        await session.execute(
            text("SELECT 1 FROM app.agent_runs WHERE run_id = :r AND user_id = :u"),
            {"r": run_id, "u": user_id},
        )
    ).first()
    if owned is None:
        raise NotFoundError
    row = (
        await session.execute(
            text(
                "INSERT INTO app.feedback (run_id, user_id, rating, reason) VALUES (:r, :u, :rating, :reason) "
                "RETURNING feedback_id"
            ),
            {"r": run_id, "u": user_id, "rating": rating, "reason": reason},
        )
    ).first()
    assert row is not None  # noqa: S101
    return row[0]
