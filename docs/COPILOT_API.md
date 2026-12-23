# Copilot API

One HTTP contract over the two implementations (`docs/LANGGRAPH.md`, `docs/ADK.md`). All endpoints
need a bearer token and the permission `copilot:use` (admin, analyst, seller). Errors are RFC 7807
problem details.

```
POST /api/v1/copilot/chat       {"message": "...", "framework": "langgraph"|"adk", "mode": "A"|"B", "conversation_id"?: uuid}
POST /api/v1/copilot/compare    {"message": "...", "mode": "A"|"B", "conversation_id"?: uuid}
GET  /api/v1/copilot/conversations
GET  /api/v1/copilot/conversations/{conversation_id}
GET  /api/v1/copilot/runs/{run_id}
POST /api/v1/copilot/runs/{run_id}/feedback     {"rating": 1|-1, "reason"?: "..."}
```

`message` is 1 to 2000 characters. Unknown fields are rejected. A new conversation is created when
`conversation_id` is omitted; the id is returned in `run_started`. A conversation can be continued
on either framework (each keeps its own state for the same id).

## Streaming: `POST /copilot/chat`

The response is `text/event-stream`. Each event is `event: <name>` plus one line `data: <json>`.

| Event | When | Data |
|---|---|---|
| `queued` | the model server is busy | `position`, `ahead` |
| `run_started` | the run begins | `run_id`, `conversation_id`, `framework`, `mode`, `model` |
| `step_started` | a node begins | `node` |
| `trace` | every normalized step, as it completes | `seq`, `type`, `name`, `node`, `duration_ms`, `tokens_in`, `tokens_out`, `ok`, `detail` |
| `plan` | the plan exists | `action`, `intent`, `rephrased_query`, `language`, `tasks[]`, `source` (`llm` or `router`) |
| `tool_call`, `tool_result` | a tool ran | `name`, `node`; `name`, `ok`, `duration_ms`, `summary` (truncated error text) |
| `token` | the answer text | `text`: pieces that join to the answer |
| `answer` | the final answer | `status`, `language`, `markdown`, `route`, `follow_ups`, `indicative_only`, `verified`, `plan_source` |
| `chart` | one per chart | `chart`: a `ChartSpec` |
| `citations` | the answer cites reviews | `citations[]` |
| `needs_input` | the run paused for a person | `payload` (unused while human in the loop is off) |
| `run_finished` | the run is stored | `run_id`, `status`, `metrics` |
| `error` | the run ended abnormally | `code`, `message`, `run_id` |

Order of a normal run: `run_started`, then `step_started`, `trace`, `tool_*` and `plan` as work
happens, then `token`s, `answer`, `chart`s, `citations`, `run_finished`. A refused question has no
`plan`. `error` codes: `queue_full`, `queue_timeout`, `run_timeout`, `internal_error`.

The answer is composed deterministically from the workers' data, so `token` events chunk the
finished text; they are not tokens of a language model. Every event has a Pydantic model in
`marketplace_api/copilot/models.py` (`EVENT_MODELS`), which the responses are built from and the
contract tests validate against.

Before the stream starts, problems are plain HTTP errors: 401, 403 (viewer), 404 (conversation not
yours), 422 (invalid body), 429 (`copilot-rate-limit`, with `Retry-After`), 503 (`copilot-busy` when
the queue is full, `framework-unavailable`, `llm-unavailable` when the model server does not answer,
with `Retry-After: 15`; check `GET /copilot/status` first).

## Comparison: `POST /copilot/compare`

Runs `langgraph` and then `adk` on the same message, holding the model slot for both so nothing is
measured in between, and returns `{conversation_id, mode, timing_note, runs: [...]}`. Each run has
`status`, `plan`, `answer`, `charts`, `citations`, `metrics`, `trace` and `error`. The timings are
sequential measurements on a single model server, as `timing_note` says; the controlled comparison
is the benchmark of the next phase. Both runs are stored; the conversation gets one user message and
one assistant message per framework.

## Concurrency and limits

A single model server serves one request at a time, so `RunGate` allows `COPILOT_MAX_CONCURRENT`
(default 1) runs and a queue of `COPILOT_QUEUE_SIZE` (8). A waiting run gets `queued`; a wait longer
than `COPILOT_QUEUE_TIMEOUT_SECONDS` (60) ends with `error: queue_timeout`; a run longer than
`COPILOT_RUN_TIMEOUT_SECONDS` (300) is stopped with `run_timeout`. A client that disconnects ends the
run as `cancelled`; it is still stored. The per user limit is `COPILOT_RATE_PER_MINUTE` (20), a
sliding window in memory (per process).

## Storage

| Table | Content |
|---|---|
| `app.conversations`, `app.messages` | the conversation and its messages (assistant messages carry the answer and the run id in `payload`) |
| `app.agent_runs` | one row per run: framework, mode, model, status (`queued`, `running`, `finished`, `failed`, `cancelled`, `timeout`, `rejected`), query, metrics |
| `app.agent_steps` | the normalized trace: `seq`, `event_type`, `node`, `duration_ms`, payload (name, ok, tokens, detail) |
| `app.feedback` | thumbs and reason |
| `app.audit_log` | `copilot_run` per run, without the question text |

A run is stored before `run_finished` is sent, so a client can read it as soon as it sees the event.

## Client script

`infra/scripts/copilot_client.py` is a plain HTTP client for any golden question on either framework:

```
COPILOT_PASSWORD=... make copilot-client EMAIL=analyst@example.com FW=adk GOLDEN=gq-004
COPILOT_PASSWORD=... make copilot-client EMAIL=analyst@example.com Q="What was GMV in 2017?" COMPARE=1
```

It prints the plan, the answer and the normalized trace table (`seq`, type, name, node, ms, tokens).
A test runs it against the app on a real socket for both frameworks and for a comparison.

## Implementation notes

* `marketplace_api/copilot/engines.py` builds each framework on first use (LangGraph with the
  Postgres checkpointer pool, ADK with the Postgres session service and LiteLLM) and closes them at
  shutdown. Tests inject stand-in engines.
* `events.py` maps adapter events to the typed events. The plan event needs the rephrased query and
  the tasks, which both adapters now put in the detail of their plan trace event.
* Human in the loop is disabled here (`interactive` and `require_sql_approval` stay off); the
  adapters implement it and an approval endpoint can be added without changing the stream.
