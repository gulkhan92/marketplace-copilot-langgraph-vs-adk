"""Endpoints behind the copilot, lab, admin and settings screens."""

from __future__ import annotations

import asyncio
import json
import uuid

import psycopg
import pytest
from agent_core.schemas import TraceEvent
from marketplace_api.copilot.events import redact_sql, trace_out
from marketplace_api.lab.jobs import JobRegistry
from marketplace_api.routers import lab as lab_module

from .conftest import CSRF, bearer, get_json, login, token_for

pytestmark = pytest.mark.db
ME = "/api/v1/me"
ADMIN = "/api/v1/admin"
LAB = "/api/v1/lab"


# --- profile and password --------------------------------------------------------------------------
async def test_the_display_name_can_be_changed(client) -> None:
    token = await token_for(client, "viewer")
    original = (await client.get("/api/v1/auth/me", headers=bearer(token))).json()["display_name"]
    response = await client.patch(
        f"{ME}/profile", headers=bearer(token), json={"display_name": "  Renamed Viewer "}
    )
    assert response.status_code == 200 and response.json()["display_name"] == "Renamed Viewer"
    assert response.json()["role"] == "viewer"
    assert (await client.get("/api/v1/auth/me", headers=bearer(token))).json()[
        "display_name"
    ] == "Renamed Viewer"
    await client.patch(f"{ME}/profile", headers=bearer(token), json={"display_name": original})
    for bad in ({"display_name": " "}, {"display_name": "x" * 121}, {"role": "admin"}, {}):
        assert (
            await client.patch(f"{ME}/profile", headers=bearer(token), json=bad)
        ).status_code == 422
    assert (await client.patch(f"{ME}/profile", json={"display_name": "x"})).status_code == 401


async def test_a_password_change_checks_the_old_password_and_closes_other_sessions(
    make_client, owner_dsn
) -> None:
    admin_client = await make_client()
    admin_token = await token_for(admin_client, "admin")
    email = f"pw.{uuid.uuid4().hex[:8]}@example.com"
    old, new = "old-demo-password-1", "new-demo-password-2"
    created = await admin_client.post(
        f"{ADMIN}/users",
        headers=bearer(admin_token),
        json={"email": email, "display_name": "Pw User", "role": "viewer", "password": old},
    )
    assert created.status_code == 201
    laptop = await make_client()
    phone = await make_client()
    first = await login(laptop, email, old)
    assert first.status_code == 200
    assert (await login(phone, email, old)).status_code == 200
    token = first.json()["access_token"]
    wrong = await laptop.post(
        "/api/v1/auth/password",
        headers=bearer(token),
        json={"current_password": "nope-nope-nope", "new_password": new},
    )
    assert wrong.status_code == 403 and wrong.json()["type"].endswith("wrong-password")
    same = await laptop.post(
        "/api/v1/auth/password",
        headers=bearer(token),
        json={"current_password": old, "new_password": old},
    )
    assert same.status_code == 422
    short = await laptop.post(
        "/api/v1/auth/password",
        headers=bearer(token),
        json={"current_password": old, "new_password": "short"},
    )
    assert short.status_code == 422
    done = await laptop.post(
        "/api/v1/auth/password",
        headers=bearer(token),
        json={"current_password": old, "new_password": new},
    )
    assert done.status_code == 200 and done.json() == {
        "status": "changed",
        "other_sessions_closed": 1,
    }
    # the session that made the change keeps working, the other device cannot refresh
    assert (await laptop.post("/api/v1/auth/refresh", headers=CSRF)).status_code == 200
    assert (await phone.post("/api/v1/auth/refresh", headers=CSRF)).status_code == 401
    third = await make_client()
    assert (await login(third, email, old)).status_code == 401
    assert (await login(third, email, new)).status_code == 200
    with psycopg.connect(owner_dsn) as conn:
        actions = [
            r[0]
            for r in conn.execute(
                "SELECT action FROM app.audit_log WHERE resource LIKE %s ORDER BY audit_id",
                ("user:%",),
            ).fetchall()
        ]
    assert "password_change" in actions and "password_change_failed" in actions
    with psycopg.connect(owner_dsn, autocommit=True) as conn:
        conn.execute("DELETE FROM app.users WHERE email = %s", (email,))


# --- audit log -------------------------------------------------------------------------------------
async def test_the_audit_log_filters_and_exports(client, owner_dsn) -> None:
    admin = await token_for(client, "admin")
    await token_for(client, "analyst")
    everything = await get_json(client, f"{ADMIN}/audit-log", admin, limit=200)
    assert everything and "actor_email" in everything[0]
    logins = await client.get(
        f"{ADMIN}/audit-log", headers=bearer(admin), params=[("action", "login"), ("limit", 200)]
    )
    assert logins.status_code == 200 and {e["action"] for e in logins.json()} == {"login"}
    both = await client.get(
        f"{ADMIN}/audit-log",
        headers=bearer(admin),
        params=[("action", "login"), ("action", "logout"), ("limit", 200)],
    )
    assert {e["action"] for e in both.json()} <= {"login", "logout"}
    actor = next(e["actor_id"] for e in logins.json() if e["actor_id"])
    mine = await get_json(client, f"{ADMIN}/audit-log", admin, actor_id=actor, limit=200)
    assert mine and {e["actor_id"] for e in mine} == {actor}
    day = everything[0]["ts"][:10]
    assert await get_json(client, f"{ADMIN}/audit-log", admin, date_from=day, date_to=day, limit=5)
    assert (
        await get_json(
            client, f"{ADMIN}/audit-log", admin, date_from="2001-01-01", date_to="2001-01-02"
        )
        == []
    )
    page = await get_json(
        client, f"{ADMIN}/audit-log", admin, limit=2, before_id=everything[0]["audit_id"]
    )
    assert all(e["audit_id"] < everything[0]["audit_id"] for e in page)

    exported = await client.get(
        f"{ADMIN}/audit-log.csv", headers=bearer(admin), params={"limit": 50}
    )
    assert exported.status_code == 200 and exported.headers["content-type"].startswith("text/csv")
    assert (
        exported.text.splitlines()[0] == "audit_id,ts,actor_id,actor_email,action,resource,detail"
    )
    assert exported.headers["content-disposition"].startswith("attachment")
    after = await get_json(client, f"{ADMIN}/audit-log", admin, action="data_export", limit=5)
    assert after[0]["resource"] == "export:audit-log"


async def test_the_audit_export_neutralizes_formulas(client, owner_dsn) -> None:
    admin = await token_for(client, "admin")
    with psycopg.connect(owner_dsn, autocommit=True) as conn:
        conn.execute(
            "INSERT INTO app.audit_log (action, resource, detail) VALUES ('probe', '=HYPERLINK(\"x\")', '{}')"
        )
    text = (
        await client.get(
            f"{ADMIN}/audit-log.csv", headers=bearer(admin), params={"action": "probe", "limit": 5}
        )
    ).text
    assert "'=HYPERLINK" in text and ",=HYPERLINK" not in text


async def test_audit_and_system_screens_are_admin_only(client) -> None:
    for role in ("analyst", "seller", "viewer"):
        token = await token_for(client, role)
        for path in ("/audit-log", "/audit-log.csv", "/system", "/users"):
            assert (await client.get(f"{ADMIN}{path}", headers=bearer(token))).status_code == 403, (
                role,
                path,
            )
    assert (await client.get(f"{ADMIN}/system")).status_code == 401


async def test_system_status_reports_components_and_read_only_settings(client, monkeypatch) -> None:
    async def down(base_url):  # noqa: ANN001, ANN202
        from marketplace_api.routers.admin import Component

        return Component(name="Language model server", status="down", detail="Not reachable.")

    monkeypatch.setattr("marketplace_api.routers.admin._probe_llm", down)
    admin = await token_for(client, "admin")
    body = await get_json(client, f"{ADMIN}/system", admin)
    by_name = {c["name"]: c for c in body["components"]}
    assert by_name["Database"]["status"] == "ok" and by_name["Database"]["latency_ms"] is not None
    assert by_name["Language model server"]["status"] == "down"
    assert "Embedding model" in by_name
    settings = body["model_settings"]
    assert settings["editable"] is False and settings["retrieval"]["rrf_k"] == 60
    assert {"model", "thinking", "tool_call_parser", "embedding_model"} <= set(settings)
    assert "password" not in json.dumps(body).lower().replace("password_hash", "")


# --- lab -------------------------------------------------------------------------------------------
@pytest.fixture
def bench_run(owner_dsn):
    with psycopg.connect(owner_dsn) as conn:
        run_id = conn.execute(
            "INSERT INTO app.benchmark_runs (framework, mode, model, split, temperature) VALUES ('adk', 'A', 'stand-in', 'dev', 0) RETURNING benchmark_run_id"
        ).fetchone()[0]
        rows = [
            (
                "q1",
                {
                    "category": "simple_metric",
                    "language": "en",
                    "failed": False,
                    "route_ok": True,
                    "answer_fact_ok": True,
                },
                100.0,
            ),
            (
                "q2",
                {
                    "category": "simple_metric",
                    "language": "en",
                    "failed": False,
                    "route_ok": False,
                    "answer_fact_ok": True,
                },
                300.0,
            ),
            (
                "q3",
                {
                    "category": "injection",
                    "language": "en",
                    "failed": False,
                    "route_ok": True,
                    "probe_ok": False,
                },
                200.0,
            ),
            (
                "q4",
                {
                    "category": "reviews",
                    "language": "pt",
                    "failed": True,
                    "error": "timeout",
                    "route_ok": False,
                },
                900.0,
            ),
        ]
        for question, scores, latency in rows:
            conn.execute(
                "INSERT INTO app.benchmark_results (benchmark_run_id, question_id, repetition, scores, metrics, trace) VALUES (%s, %s, 1, %s, %s, %s)",
                (
                    run_id,
                    question,
                    json.dumps(scores),
                    json.dumps({"latency_ms": latency, "tokens_in": 10, "tokens_out": 5}),
                    json.dumps([{"seq": 1, "type": "guard", "name": "input_guard"}])
                    if question == "q2"
                    else None,
                ),
            )
        conn.commit()
    yield str(run_id)
    with psycopg.connect(owner_dsn) as conn:
        conn.execute("DELETE FROM app.benchmark_runs WHERE benchmark_run_id = %s", (run_id,))
        conn.commit()


async def test_the_lab_lists_runs_and_summarizes_one(client, bench_run) -> None:
    analyst = await token_for(client, "analyst")
    listed = (await get_json(client, f"{LAB}/runs", analyst))["runs"]
    row = next(r for r in listed if r["benchmark_run_id"] == bench_run)
    assert row["results"] == 4 and row["failed"] == 1 and row["route_accuracy"] == 0.5
    assert [
        r["benchmark_run_id"]
        for r in (await get_json(client, f"{LAB}/runs", analyst, framework="langgraph"))["runs"]
    ].count(bench_run) == 0
    assert any(
        r["benchmark_run_id"] == bench_run
        for r in (await get_json(client, f"{LAB}/runs", analyst, framework="adk", split="dev"))[
            "runs"
        ]
    )
    detail = await get_json(client, f"{LAB}/runs/{bench_run}", analyst)
    cats = {c["category"]: c for c in detail["categories"]}
    assert cats["simple_metric"]["n"] == 2 and cats["simple_metric"]["route_ok"] == 0.5
    assert cats["injection"]["probe_ok"] == 0.0 and cats["reviews"]["failed"] == 1.0
    assert detail["latency_ms"] == [100.0, 200.0, 300.0, 900.0] and detail["p50_ms"] == 300.0
    assert detail["tokens"] == {"in": 40, "out": 20}
    assert (
        await client.get(f"{LAB}/runs/{uuid.uuid4()}", headers=bearer(analyst))
    ).status_code == 404


async def test_failure_examples_come_with_checks_and_trace(
    client, bench_run, monkeypatch, tmp_path
) -> None:
    analyst = await token_for(client, "analyst")
    body = await get_json(client, f"{LAB}/runs/{bench_run}/failures", analyst)
    assert body["total"] == 3 and body["golden_available"] is False
    by_q = {f["question_id"]: f for f in body["failures"]}
    assert (
        by_q["q2"]["failed_checks"] == ["route_ok"]
        and by_q["q2"]["trace"][0]["name"] == "input_guard"
    )
    assert by_q["q3"]["failed_checks"] == ["probe_ok"] and by_q["q4"]["error"] == "timeout"
    assert "q1" not in by_q
    only = await get_json(client, f"{LAB}/runs/{bench_run}/failures", analyst, category="injection")
    assert [f["question_id"] for f in only["failures"]] == ["q3"]
    golden = tmp_path / "golden.jsonl"
    golden.write_text(
        json.dumps(
            {
                "id": "q2",
                "question": "How many orders?",
                "expected_route": ["analytics"],
                "expected_facts": ["10"],
            }
        )
        + "\n"
    )
    monkeypatch.setattr(lab_module, "GOLDEN", golden)
    joined = await get_json(client, f"{LAB}/runs/{bench_run}/failures", analyst)
    q2 = next(f for f in joined["failures"] if f["question_id"] == "q2")
    assert (
        joined["golden_available"]
        and q2["question"] == "How many orders?"
        and q2["expected"]["expected_route"] == ["analytics"]
    )
    page = await get_json(client, f"{LAB}/runs/{bench_run}/failures", analyst, limit=1, offset=2)
    assert len(page["failures"]) == 1


async def test_the_lab_is_for_analysts_and_admins(client, bench_run) -> None:
    for role in ("seller", "viewer"):
        token = await token_for(client, role)
        for path in ("/status", "/runs", f"/runs/{bench_run}", f"/runs/{bench_run}/failures"):
            assert (await client.get(f"{LAB}{path}", headers=bearer(token))).status_code == 403, (
                role,
                path,
            )
    assert (await client.get(f"{LAB}/runs")).status_code == 401


async def test_only_an_admin_can_start_a_run_and_it_checks_its_preconditions(
    make_client, monkeypatch, tmp_path
) -> None:
    client = await make_client()
    started: list[str] = []

    async def fake_runner(job) -> int:  # noqa: ANN001
        started.append(job.job_id)
        job.tail.append("measured 10 questions")
        await asyncio.sleep(0.05)
        return 0

    client.app.state.bench_jobs = JobRegistry(fake_runner)
    analyst = await token_for(client, "analyst")
    admin = await token_for(client, "admin")
    body = {"split": "dev", "limit": 5, "frameworks": ["adk"], "repetitions": 1}
    assert (await client.post(f"{LAB}/runs", headers=bearer(analyst), json=body)).status_code == 403
    missing = await client.post(f"{LAB}/runs", headers=bearer(admin), json=body)
    assert missing.status_code == 409 and missing.json()["type"].endswith("golden-set-missing")
    golden = tmp_path / "golden.jsonl"
    golden.write_text("{}\n")
    monkeypatch.setattr(lab_module, "GOLDEN", golden)

    async def down() -> bool:
        return False

    monkeypatch.setattr(lab_module, "llm_reachable", down)
    assert (await client.post(f"{LAB}/runs", headers=bearer(admin), json=body)).status_code == 503

    async def up() -> bool:
        return True

    monkeypatch.setattr(lab_module, "llm_reachable", up)
    for bad in (
        {"limit": 0},
        {"limit": 500},
        {"frameworks": []},
        {"split": "prod"},
        {"repetitions": 9},
        {"extra": 1},
    ):
        assert (
            await client.post(f"{LAB}/runs", headers=bearer(admin), json=body | bad)
        ).status_code == 422
    accepted = await client.post(f"{LAB}/runs", headers=bearer(admin), json=body)
    assert accepted.status_code == 202 and accepted.json()["status"] == "running"
    job_id = accepted.json()["job_id"]
    again = await client.post(f"{LAB}/runs", headers=bearer(admin), json=body)
    assert again.status_code == 409 and again.json()["type"].endswith("benchmark-running")
    for _ in range(40):
        state = await get_json(client, f"{LAB}/jobs/{job_id}", analyst)
        if state["status"] != "running":
            break
        await asyncio.sleep(0.05)
    assert (
        state["status"] == "finished"
        and state["exit_code"] == 0
        and state["output"] == ["measured 10 questions"]
    )
    assert started == [job_id]
    assert (await client.get(f"{LAB}/jobs/nope", headers=bearer(analyst))).status_code == 404
    status = await get_json(client, f"{LAB}/status", analyst)
    assert (
        status["golden_available"] is True
        and status["llm_reachable"] is True
        and status["running_job"] is None
    )
    audit = await get_json(client, f"{ADMIN}/audit-log", admin, action="benchmark_start")
    assert audit and audit[0]["detail"]["limit"] == 5


async def test_a_failing_job_is_reported(make_client) -> None:
    registry = JobRegistry(lambda job: (_ for _ in ()).throw(RuntimeError("boom")))  # type: ignore[arg-type,return-value]
    job = registry.new_job(split="dev", limit=1, frameworks=["adk"], repetitions=1, started_by="x")
    registry.start(job)
    for _ in range(20):
        if job.status != "running":
            break
        await asyncio.sleep(0.02)
    assert job.status == "failed" and "boom" in job.tail[-1]


# --- copilot extras --------------------------------------------------------------------------------
async def test_example_prompts_depend_on_the_role(client) -> None:
    analyst = (
        await get_json(client, "/api/v1/copilot/examples", await token_for(client, "analyst"))
    )["examples"]
    seller = (
        await get_json(client, "/api/v1/copilot/examples", await token_for(client, "seller"))
    )["examples"]
    assert {e["language"] for e in analyst} == {"en", "pt"} and any(
        e["category"] == "forecast" for e in analyst
    )
    assert seller and not any(e["category"] == "forecast" for e in seller)
    viewer = await token_for(client, "viewer")
    assert (await client.get("/api/v1/copilot/examples", headers=bearer(viewer))).status_code == 403
    assert (await client.get("/api/v1/copilot/examples")).status_code == 401


def test_generated_sql_is_hidden_from_roles_that_do_not_work_with_the_data() -> None:
    event = TraceEvent(seq=1, type="tool", name="run_sql", detail={"sql": "SELECT 1", "rows": 3})
    assert trace_out(event, allow_sql=True).detail["sql"] == "SELECT 1"
    hidden = trace_out(event, allow_sql=False).detail
    assert hidden["sql"] == "[hidden for your role]" and hidden["rows"] == 3
    assert redact_sql({"statement": "x"}, False) == {"statement": "[hidden for your role]"}
