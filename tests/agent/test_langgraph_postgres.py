"""Checkpoints in Postgres (schema lg): a run that pauses can be resumed by another graph
instance on another connection pool, which is what a restart of the API process looks like."""

from __future__ import annotations

import uuid

import psycopg
import pytest
from agents_langgraph import GraphOptions, LangGraphCopilot
from agents_langgraph.checkpoint import open_checkpointer
from agents_langgraph.common import IdentityError
from lg_helpers import ANALYST, clarify_then_answer, make_pipeline, plan, scripted

pytestmark = pytest.mark.db

ADMIN = __import__("agent_core.schemas", fromlist=["RunContext"]).RunContext(
    role="admin", user_id="admin-1"
)


@pytest.fixture
def thread() -> str:
    return f"test-{uuid.uuid4().hex[:12]}"


@pytest.fixture(autouse=True)
def cleanup(settings, thread):
    yield
    with psycopg.connect(settings.dsn("app_user"), autocommit=True) as conn:
        for table in ("checkpoint_writes", "checkpoint_blobs", "checkpoints"):
            conn.execute(f"DELETE FROM lg.{table} WHERE thread_id = %s", (thread,))  # noqa: S608


async def test_the_tables_live_in_schema_lg_and_the_thread_id_is_the_conversation_id(
    env, settings, thread
) -> None:
    llm = scripted(plan_json=plan(("analytics", "Orders in August 2017")))
    async with open_checkpointer(settings, setup=True) as saver:
        copilot = LangGraphCopilot(make_pipeline(env, llm), checkpointer=saver)
        result = await copilot.arun("Orders in August 2017", ANALYST, thread_id=thread)
    assert result.extras["thread_id"] == thread
    with psycopg.connect(settings.dsn("app_user")) as conn:
        tables = {
            r[0]
            for r in conn.execute(
                "SELECT table_name FROM information_schema.tables WHERE table_schema = 'lg'"
            ).fetchall()
        }
        stored = conn.execute(
            "SELECT count(*) FROM lg.checkpoints WHERE thread_id = %s", (thread,)
        ).fetchone()[0]
        public = conn.execute(
            "SELECT count(*) FROM information_schema.tables WHERE table_name = 'checkpoints' AND table_schema <> 'lg'"
        ).fetchone()[0]
    assert {
        "checkpoints",
        "checkpoint_blobs",
        "checkpoint_writes",
        "checkpoint_migrations",
    } <= tables
    assert stored >= 5 and public == 0


async def test_a_paused_run_resumes_in_another_process_like_instance(env, settings, thread) -> None:
    options = GraphOptions(interactive=True)
    async with open_checkpointer(settings, setup=True) as saver:
        first = LangGraphCopilot(
            make_pipeline(env, clarify_then_answer()), checkpointer=saver, options=options
        )
        paused = await first.arun("How are things going?", ANALYST, thread_id=thread)
    assert paused.extras["interrupted"]

    # a new pool, a new graph instance and a new model client: nothing is shared but Postgres
    async with open_checkpointer(settings) as saver:
        second = LangGraphCopilot(
            make_pipeline(env, clarify_then_answer()), checkpointer=saver, options=options
        )
        pending = await second.pending_interrupts(thread, ANALYST)
        assert pending and pending[0]["payload"]["type"] == "clarification"
        done = await second.aresume(thread, "orders in August 2017", ANALYST)
        history = await second.messages(thread, ANALYST)
    assert done.answer.status == "answered" and done.plan_source == "llm"
    assert [e.seq for e in done.trace] == list(range(1, len(done.trace) + 1))
    assert [m["role"] for m in history][-1] == "assistant" and len(history) == 3


async def test_sql_approval_survives_a_restart_and_checks_the_approver(
    env, settings, thread
) -> None:
    options = GraphOptions(require_sql_approval=True)

    def copilot(saver) -> LangGraphCopilot:
        llm = scripted(plan_json=plan(("analytics", "Total GMV?")), spec='{"metrics": ["nope"]}')
        return LangGraphCopilot(make_pipeline(env, llm), checkpointer=saver, options=options)

    async with open_checkpointer(settings, setup=True) as saver:
        paused = await copilot(saver).arun("Total GMV?", ANALYST, thread_id=thread)
    assert paused.extras["interrupt"]["type"] == "sql_approval"
    async with open_checkpointer(settings) as saver:
        again = copilot(saver)
        with pytest.raises(PermissionError):
            await again.aresume(thread, True, ANALYST, approver=ANALYST)
        with pytest.raises(IdentityError):
            await again.aresume(thread, True, ADMIN, approver=ADMIN)  # not the owner
        done = await again.aresume(thread, True, ANALYST, approver=ADMIN)
    assert done.results[0].path == "sql" and done.results[0].status == "ok"


async def test_state_in_postgres_is_plain_json(env, settings, thread) -> None:
    """Checkpoints hold JSON only, so any process can read them and no pickled objects exist."""
    llm = scripted(plan_json=plan(("analytics", "Orders in August 2017")))
    async with open_checkpointer(settings, setup=True) as saver:
        copilot = LangGraphCopilot(make_pipeline(env, llm), checkpointer=saver)
        await copilot.arun("Orders in August 2017", ANALYST, thread_id=thread)
    with psycopg.connect(settings.dsn("app_user")) as conn:
        kinds = {
            r[0]
            for r in conn.execute(
                "SELECT DISTINCT type FROM lg.checkpoint_blobs WHERE thread_id = %s", (thread,)
            ).fetchall()
        }
    assert "pickle" not in kinds
