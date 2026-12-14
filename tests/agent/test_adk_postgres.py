"""ADK sessions in Postgres (schema adk, asyncpg): a paused run resumes through another copilot
instance on another engine, which is what an API restart looks like."""

from __future__ import annotations

import uuid

import psycopg
import pytest
from adk_helpers import ADMIN, ANALYST, SQL, clarify_then_answer, make_copilot, plan, scripted
from agents_adk import AdkOptions
from agents_adk.session import make_session_service, setup_schema

pytestmark = pytest.mark.db


@pytest.fixture
def thread() -> str:
    return f"test-{uuid.uuid4().hex[:12]}"


@pytest.fixture
async def service(settings):
    await setup_schema(settings)
    svc = make_session_service(settings)
    yield svc
    await svc.close()


@pytest.fixture(autouse=True)
def cleanup(settings, thread):
    yield
    with psycopg.connect(settings.dsn("app_user"), autocommit=True) as conn:
        conn.execute("DELETE FROM adk.events WHERE session_id = %s", (thread,))
        conn.execute("DELETE FROM adk.sessions WHERE id = %s", (thread,))


async def test_the_tables_live_in_schema_adk_and_the_session_id_is_the_conversation_id(
    env, settings, service, thread
) -> None:
    llm = scripted(plan_json=plan(("analytics", "Orders in August 2017")))
    copilot = make_copilot(env, llm, service=service)
    result = await copilot.arun("Orders in August 2017", ANALYST, thread_id=thread)
    assert result.extras["thread_id"] == thread and result.answer.status == "answered"
    with psycopg.connect(settings.dsn("app_user")) as conn:
        tables = {
            r[0]
            for r in conn.execute(
                "SELECT table_name FROM information_schema.tables WHERE table_schema = 'adk'"
            ).fetchall()
        }
        stored = conn.execute(
            "SELECT count(*) FROM adk.events WHERE session_id = %s", (thread,)
        ).fetchone()[0]
        outside = conn.execute(
            "SELECT count(*) FROM information_schema.tables WHERE table_name = 'sessions' AND table_schema <> 'adk'"
        ).fetchone()[0]
    assert {"sessions", "events", "app_states", "user_states"} <= tables
    assert stored >= 8 and outside == 0


async def test_a_paused_run_resumes_through_another_instance(env, settings, thread) -> None:
    options = AdkOptions(interactive=True)
    first_service = make_session_service(settings)
    first = make_copilot(env, clarify_then_answer(), service=first_service, options=options)
    paused = await first.arun("How are things going?", ANALYST, thread_id=thread)
    assert paused.extras["interrupted"]
    await first_service.close()

    # a new engine, a new workflow and a new model: nothing is shared but Postgres
    second_service = make_session_service(settings)
    try:
        second = make_copilot(env, clarify_then_answer(), service=second_service, options=options)
        pending = await second.pending_interrupts(thread, ANALYST)
        assert pending and pending[0]["payload"]["type"] == "clarification"
        done = await second.aresume(thread, "orders in August 2017", ANALYST)
        history = await second.messages(thread, ANALYST)
    finally:
        await second_service.close()
    assert done.answer.status == "answered" and done.plan_source == "llm"
    assert [e.seq for e in done.trace] == list(range(1, len(done.trace) + 1))
    assert [e.name for e in done.trace].count("input_guard") == 2  # both parts of the turn
    assert [m["role"] for m in history][-1] == "assistant"


async def test_sql_approval_survives_a_restart_and_checks_the_approver(
    env, settings, thread
) -> None:
    options = AdkOptions(require_sql_approval=True)

    def build(service):
        llm = scripted(
            plan_json=plan(("analytics", "Total GMV?")), calls=[("run_guarded_sql", {"sql": SQL})]
        )
        return make_copilot(env, llm, service=service, options=options)

    first_service = make_session_service(settings)
    paused = await build(first_service).arun("Total GMV?", ANALYST, thread_id=thread)
    assert paused.extras["interrupt"]["type"] == "sql_approval"
    await first_service.close()
    second_service = make_session_service(settings)
    try:
        again = build(second_service)
        with pytest.raises(PermissionError):
            await again.aresume(thread, True, ANALYST, approver=ANALYST)
        with pytest.raises(KeyError):
            await again.aresume(thread, True, ADMIN, approver=ADMIN)  # not the owner
        done = await again.aresume(thread, True, ANALYST, approver=ADMIN)
    finally:
        await second_service.close()
    assert done.results[0].path == "sql" and done.results[0].status == "ok"
    assert any(e.name == "sql_approval" and e.ok for e in done.trace)


async def test_state_in_postgres_holds_no_identity_or_secret(
    env, settings, service, thread
) -> None:
    llm = scripted(plan_json=plan(("analytics", "Orders in August 2017")))
    await make_copilot(env, llm, service=service).arun(
        "Orders in August 2017", ANALYST, thread_id=thread
    )
    with psycopg.connect(settings.dsn("app_user")) as conn:
        state = conn.execute(
            "SELECT state::text FROM adk.sessions WHERE id = %s", (thread,)
        ).fetchone()[0]
    assert "temp:identity" not in state and "password" not in state.lower()
