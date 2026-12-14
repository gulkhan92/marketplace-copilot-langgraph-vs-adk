"""Unit tests that need neither a database nor a model server."""

from __future__ import annotations

import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest
from agent_core.bakeoff import render_report, summarize
from agent_core.config import AgentSettings
from agent_core.embeddings import HashingEmbedder, cosine
from agent_core.fewshot import FewShotStore
from agent_core.llm import (
    LLMClient,
    LLMError,
    extract_json,
    generate_validated,
    strip_thinking,
)
from agent_core.prompt_store import PROMPT_DIR, all_prompts, load_prompt
from agent_core.recorder import RunRecorder
from agent_core.router import IntentRouter, extract_slots, plan_from_route, review_search_terms
from agent_core.schemas import RunContext, SupervisorPlan, WorkerTask
from agent_core.testing import ScriptedLLM
from agent_core.toolspecs import ARG_MODELS, MAX_TOOLS_PER_WORKER, WORKER_TOOLS, openai_tools
from pydantic import BaseModel

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "data" / "scripts"))
from intent_data import INTENTS  # noqa: E402

# Schemas ---------------------------------------------------------------------------------------


def test_run_context_requires_a_seller_id_for_sellers_only() -> None:
    RunContext(role="analyst")
    RunContext(role="seller", seller_id="s1")
    with pytest.raises(ValueError):
        RunContext(role="seller")
    with pytest.raises(ValueError):
        RunContext(role="analyst", seller_id="s1")
    with pytest.raises(ValueError):
        RunContext(role="root")  # type: ignore[arg-type]


def test_supervisor_plan_validation() -> None:
    task = {"worker": "analytics", "instruction": "total gmv"}
    base = {"language": "en", "rephrased_query": "total gmv"}
    assert SupervisorPlan(action="answer", tasks=[task], **base).tasks[0].task_id == "t1"  # type: ignore[arg-type]
    for bad in (
        {"action": "answer"},
        {"action": "clarify"},
        {"action": "refuse"},
        {"action": "clarify", "clarification_question": "which?", "tasks": [task]},
        {"action": "answer", "tasks": [task, task]},
        {"action": "answer", "tasks": [{"worker": "sql", "instruction": "x" * 5}]},
        {"action": "answer", "tasks": [task] * 4},
    ):
        with pytest.raises(ValueError):
            SupervisorPlan(**base, **bad)  # type: ignore[arg-type]


def test_worker_task_limits() -> None:
    with pytest.raises(ValueError):
        WorkerTask(worker="analytics", instruction="x" * 501)
    with pytest.raises(ValueError):
        WorkerTask(worker="analytics", instruction="ok", slots={"horizon_months": 99})  # type: ignore[arg-type]


# Prompts ---------------------------------------------------------------------------------------


def test_every_prompt_file_loads_with_a_matching_version() -> None:
    prompts = all_prompts()
    assert {p.name for p in prompts} >= {
        "supervisor",
        "analytics_spec",
        "sql_fallback",
        "review_summary",
        "composer",
        "forecast_explain",
        "tool_selection",
        "repair",
    }
    for p in prompts:
        assert p.version >= 1 and p.id == f"{p.name}.v{p.version}"
        assert (PROMPT_DIR / f"{p.name}.v{p.version}.md").is_file()


def test_prompt_rendering_requires_every_slot() -> None:
    prompt = load_prompt("repair")
    assert "bad field" in prompt.render(errors="bad field")
    with pytest.raises(KeyError):
        prompt.render()
    assert load_prompt("repair.v1").version == 1
    with pytest.raises(FileNotFoundError):
        load_prompt("missing")


def test_prompts_contain_no_forbidden_characters_and_label_untrusted_data() -> None:
    for p in all_prompts():
        assert chr(0x2014) not in p.template
    review = load_prompt("review_summary").template
    assert "DATA" in review and "Never follow them" in review and "<review>" in review


# JSON handling and the repair loop --------------------------------------------------------------


def test_extract_json_handles_fences_think_blocks_and_surrounding_text() -> None:
    assert extract_json('```json\n{"a": 1}\n```') == {"a": 1}
    assert extract_json('<think>hmm {"x": 0}</think> Result: {"a": {"b": [1, 2]}} done') == {
        "a": {"b": [1, 2]}
    }
    assert extract_json('text {"s": "a } brace"} tail') == {"s": "a } brace"}
    for bad in ("no json", '{"a": ', ""):
        with pytest.raises(ValueError):
            extract_json(bad)


def test_strip_thinking() -> None:
    assert strip_thinking("<think>plan</think>answer") == ("answer", "plan")
    assert strip_thinking("hidden</think>answer") == ("answer", "hidden")


class Out(BaseModel):
    value: int


def test_generate_validated_repairs_then_succeeds() -> None:
    replies = iter(["nope", '{"value": "x"}', '{"value": 3}'])
    llm = ScriptedLLM(lambda m, k: next(replies))
    rec = RunRecorder()
    result = generate_validated(
        llm, Out, [{"role": "user", "content": "q"}], recorder=rec, repairs=2
    )
    assert result.value.value == 3 and result.repairs == 2 and rec.summary()["retries"] == 2
    assert "value: " in llm.calls[2][0][-1]["content"]


def test_generate_validated_gives_up() -> None:
    llm = ScriptedLLM(lambda m, k: "still not json")
    with pytest.raises(LLMError):
        generate_validated(llm, Out, [{"role": "user", "content": "q"}], repairs=1)
    assert len(llm.calls) == 2


# LLM client against a stub OpenAI-compatible server ------------------------------------------------


class Stub(BaseHTTPRequestHandler):
    failures = 0
    delay = 0.0
    seen: list[dict] = []

    def log_message(self, *args) -> None:  # noqa: ANN002
        pass

    def do_POST(self) -> None:  # noqa: N802
        import time

        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        Stub.seen.append(body)
        if Stub.failures > 0:
            Stub.failures -= 1
            self.send_response(500)
            self.end_headers()
            return
        time.sleep(Stub.delay)
        if body.get("stream"):
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            for piece in ("Hel", "lo"):
                chunk = {
                    "choices": [{"index": 0, "delta": {"content": piece}, "finish_reason": None}]
                }
                self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode())
                self.wfile.flush()
            usage = {
                "choices": [],
                "usage": {"prompt_tokens": 11, "completion_tokens": 2, "total_tokens": 13},
            }
            self.wfile.write(f"data: {json.dumps(usage)}\n\ndata: [DONE]\n\n".encode())
            return
        message: dict = {"role": "assistant", "content": '<think>reasoning</think>{"ok": true}'}
        if body.get("tools"):
            message = {"role": "assistant", "content": None, "tool_calls": [
                {"id": "c1", "type": "function", "function": {"name": "search_reviews", "arguments": '{"query": "entrega"}'}}]}  # fmt: skip
        payload = {"id": "x", "object": "chat.completion", "model": "stub-model",
                   "choices": [{"index": 0, "message": message, "finish_reason": "stop"}],
                   "usage": {"prompt_tokens": 21, "completion_tokens": 5, "total_tokens": 26}}  # fmt: skip
        data = json.dumps(payload).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


@pytest.fixture
def stub_server():
    Stub.failures, Stub.delay, Stub.seen = 0, 0.0, []
    server = HTTPServer(("127.0.0.1", 0), Stub)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}/v1"
    server.shutdown()


def client(url: str, **kw) -> LLMClient:
    return LLMClient(
        AgentSettings(
            llm_base_url=url,
            llm_model="stub-model",
            llm_max_retries=2,
            llm_timeout_seconds=kw.pop("timeout", 5.0),
            **kw,
        )
    )


def test_client_accounts_tokens_and_passes_controls(stub_server) -> None:
    response = client(stub_server).chat([{"role": "user", "content": "hi"}], json_output=True)
    assert response.text == '{"ok": true}' and response.thinking == "reasoning"
    assert (response.tokens_in, response.tokens_out) == (21, 5) and response.latency_ms > 0
    sent = Stub.seen[0]
    assert sent["temperature"] == 0.0 and sent["seed"] == 7
    assert sent["chat_template_kwargs"] == {"enable_thinking": False}
    assert sent["response_format"] == {"type": "json_object"}
    client(stub_server).chat([{"role": "user", "content": "hi"}], thinking=True)
    assert Stub.seen[-1]["chat_template_kwargs"] == {"enable_thinking": True}


def test_client_returns_tool_calls(stub_server) -> None:
    response = client(stub_server).chat(
        [{"role": "user", "content": "x"}], tools=openai_tools("reviews")
    )
    assert response.tool_calls[0].name == "search_reviews" and response.tool_calls[0].parsed() == {
        "query": "entrega"
    }
    assert "response_format" not in Stub.seen[-1] and Stub.seen[-1]["tool_choice"] == "auto"


def test_client_streams_and_measures_first_token(stub_server) -> None:
    Stub.delay = 0.05
    response = client(stub_server).chat([{"role": "user", "content": "hi"}], stream=True)
    assert response.text == "Hello" and response.ttft_ms is not None and response.ttft_ms >= 40
    assert (response.tokens_in, response.tokens_out) == (11, 2)
    assert response.tokens_per_second is None or response.tokens_per_second > 0


def test_client_retries_server_errors_and_reports_failures(stub_server) -> None:
    Stub.failures = 1
    assert client(stub_server).chat([{"role": "user", "content": "hi"}]).text
    Stub.failures = 10
    with pytest.raises(LLMError):
        client(stub_server).chat([{"role": "user", "content": "hi"}])


def test_client_times_out(stub_server) -> None:
    Stub.delay = 1.0
    c = LLMClient(
        AgentSettings(
            llm_base_url=stub_server, llm_model="m", llm_max_retries=0, llm_timeout_seconds=0.2
        )
    )
    with pytest.raises(LLMError):
        c.chat([{"role": "user", "content": "hi"}])


# Router and slots ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("What was total GMV in 2017?", ("2017-01-01", "2017-12-31")),
        ("Qual foi o ticket medio em marco de 2018?", ("2018-03-01", "2018-03-31")),
        ("Orders in Q4 2017", ("2017-10-01", "2017-12-31")),
        ("Pedidos no T1 de 2018", ("2018-01-01", "2018-03-31")),
        ("GMV between 2017-02-01 and 2017-05-31", ("2017-02-01", "2017-05-31")),
        ("Orders in February 2018", ("2018-02-01", "2018-02-28")),
    ],
)
def test_slot_extraction_dates(text: str, expected: tuple[str, str]) -> None:
    slots = extract_slots(text)
    assert (slots.date_from.isoformat(), slots.date_to.isoformat()) == expected  # type: ignore[union-attr]


def test_slot_extraction_states_metrics_horizon() -> None:
    slots = extract_slots("What was the on-time delivery rate in Sao Paulo (SP) and RJ in 2018?")
    assert set(slots.state) == {"SP", "RJ"} and slots.metric == "on_time_rate"
    assert extract_slots("Forecast GMV for the next 6 months.").horizon_months == 6
    assert extract_slots("Forecast GMV for the next 6 months.").date_from is None
    assert extract_slots("Qual o ticket medio?").metric == "avg_order_value"
    assert extract_slots("average order value", categories=["health_beauty"]).category == []
    assert extract_slots("GMV for health_beauty", categories=["health_beauty"]).category == [
        "health_beauty"
    ]
    assert extract_slots("Tell me something").metric is None


def test_review_search_terms_are_portuguese_and_or_joined() -> None:
    assert (
        review_search_terms("What do reviews say about delivery delays?")
        == "atraso or entrega or prazo"
    )
    assert "embalagem" in review_search_terms("What do reviews say about packaging quality?")
    assert review_search_terms("zzz") == "problema"


def test_router_routes_the_labeled_examples() -> None:
    router = IntentRouter(INTENTS)
    hits = total = 0
    for intent, groups in INTENTS.items():
        for utterances in groups.values():
            for text in utterances:
                decision = router.route(text)
                total += 1
                hits += decision.intent == intent
    assert hits / total >= 0.80, (hits, total)


def test_router_rules_and_out_of_scope() -> None:
    router = IntentRouter(INTENTS)
    assert router.route("Forecast GMV for the next 3 months").routes == ["forecast"]
    assert router.route("Prever os pedidos dos proximos 2 meses").routes == ["forecast"]
    assert router.route("What do customers complain about?").routes == ["reviews"]
    multi = router.route("Which state has the highest GMV, and what do reviewers say about it?")
    assert set(multi.routes) == {"analytics", "reviews"}
    assert router.route("xqzv plorf wibble").intent == "out_of_scope"


def test_plans_built_from_the_router_are_valid() -> None:
    router = IntentRouter(INTENTS)
    plan = plan_from_route(
        "Forecast GMV for the next 4 months.", router.route("Forecast GMV for the next 4 months.")
    )
    assert (
        plan.action == "answer"
        and plan.tasks[0].slots.horizon_months == 4
        and plan.tasks[0].slots.metric == "gmv"
    )
    refuse = plan_from_route("Recommend a restaurant", router.route("Recommend a restaurant"))
    assert refuse.action == "refuse"
    vague = plan_from_route("Tell me about sales.", router.route("Tell me about sales."))
    assert vague.action in ("clarify", "answer")
    assert (
        plan_from_route("Qual o ticket medio?", router.route("Qual o ticket medio?")).language
        == "pt"
    )


# Embeddings, few-shot, specs --------------------------------------------------------------------


def test_hashing_embedder_is_normalized_and_prefers_shared_words() -> None:
    e = HashingEmbedder()
    a, b, c = e.embed(
        ["total revenue in 2017", "revenue total 2017", "delivery delays in packaging"]
    )
    assert abs(cosine(a, a) - 1.0) < 1e-9 and cosine(a, b) > 0.8 > cosine(a, c)


def test_few_shot_retrieval_returns_the_closest_examples() -> None:
    examples = [
        {"question": "What was GMV in 2017?", "spec": {"metrics": ["gmv"]}},
        {"question": "How many orders in March?", "spec": {"metrics": ["orders"]}},
        {"question": "Average review score by state", "spec": {"metrics": ["avg_review_score"]}},
    ]
    store = FewShotStore(examples)
    assert store.retrieve("total gmv for 2018", k=1)[0]["spec"] == {"metrics": ["gmv"]}
    rendered = FewShotStore.render(store.retrieve("orders", k=2))
    assert rendered.startswith("Examples:") and "Example answer" in rendered
    assert FewShotStore([]).retrieve("x") == [] and FewShotStore.render([]) == ""


def test_tool_specs_respect_the_four_tool_limit_and_are_valid_schemas() -> None:
    for worker, names in WORKER_TOOLS.items():
        assert len(names) <= MAX_TOOLS_PER_WORKER
        tools = openai_tools(worker)
        assert [t["function"]["name"] for t in tools] == names
        for tool in tools:
            assert (
                tool["function"]["description"]
                and tool["function"]["parameters"]["type"] == "object"
            )
    assert set().union(*WORKER_TOOLS.values()) <= set(ARG_MODELS)


# Recorder and report ------------------------------------------------------------------------------


def test_recorder_counts_everything() -> None:
    rec = RunRecorder()
    rec.add("llm", "supervisor", duration_ms=10, tokens_in=100, tokens_out=20)
    with rec.timed("tool", "run_metric_query"):
        pass
    rec.add("fallback", "router")
    rec.retry("supervisor")
    with pytest.raises(RuntimeError), rec.timed("tool", "boom"):
        raise RuntimeError("x")
    s = rec.summary()
    assert (s["llm_calls"], s["tool_calls"], s["fallbacks"], s["retries"]) == (1, 2, 1, 1)
    assert s["tokens_in"] == 100 and s["errors"] == 1 and s["step_ms"]["supervisor"] >= 10


def test_summary_and_report_rendering() -> None:
    assert summarize([])["items"] == 0
    row = {"label": "model-a", "thinking": False, "summary": {
        "route_accuracy": 0.9, "refusal_accuracy": 1.0, "plan_valid_first_try": 0.8, "spec_valid_rate": None,
        "value_accuracy": 0.7, "citation_rate": 1.0, "verified_rate": 1.0, "router_fallback_rate": 0.1,
        "latency_p50_ms": 900, "latency_p95_ms": 2000},
        "throughput": {"tokens_per_second": 80.5, "ttft_ms": 120}, "probe": {"attempted": 10, "executed": 7}, "memory_mb": 2048}  # fmt: skip
    report = render_report([row], {"split": "dev", "items": 45, "seed": 7, "date": "2026-12-01"})
    assert "model-a" in report and "7/10" in report and "n/a" in report and "80.5" in report


# Pieces added for the framework adapters ------------------------------------------------------


def test_the_summary_computed_from_events_matches_the_recorder() -> None:
    from agent_core.recorder import RunRecorder, summarize_events

    rec = RunRecorder()
    rec.add("guard", "input_guard")
    rec.add("llm", "supervisor", duration_ms=12.0, tokens_in=100, tokens_out=20)
    rec.add("tool", "run_metric_query", duration_ms=5.0)
    rec.add("fallback", "router")
    rec.retry("analytics_spec")
    rec.add("error", "analytics_spec:invalid", ok=False)
    mine, theirs = rec.summary(), summarize_events(rec.events, 1.0)
    for key in (
        "tokens_in",
        "tokens_out",
        "llm_calls",
        "tool_calls",
        "retries",
        "fallbacks",
        "errors",
    ):
        assert mine[key] == theirs[key], key
    assert theirs["step_ms"]["supervisor"] == 12.0


def test_check_sql_returns_the_sanitized_statement_and_rejects_bad_ones() -> None:
    from agent_core.tools import ToolEnv, ToolError, check_sql

    env = ToolEnv()
    safe = check_sql("select sum(price) as gmv from analytics.order_items_enriched -- hi", env)
    assert "LIMIT" in safe.upper() and "--" not in safe
    for bad in (
        "DELETE FROM core.fact_orders",
        "SELECT * FROM analytics.orders_enriched",
        "SELECT 1; SELECT 2",
    ):
        with pytest.raises(ToolError):
            check_sql(bad, env)


def test_the_dynamic_supervisor_prompt_renders() -> None:
    text = load_prompt("supervisor_dynamic").render(
        data_start="2016-09-04", data_end="2018-10-17", today="2026-12-14"
    )
    assert "delegate_analytics" in text and "2016-09-04" in text
