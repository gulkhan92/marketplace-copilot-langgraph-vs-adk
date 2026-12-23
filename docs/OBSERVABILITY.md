# Observability

What the system records about itself, how to read it, and how to send it elsewhere. Everything
that leaves the process (metrics scraping, trace export) is off until configured.

## Signals

| Signal | Where | Enabled by |
|---|---|---|
| Structured logs | standard output, JSON in production | always (`LOG_LEVEL`) |
| Trace id on every log line, response and database session | `trace_id` field, `X-Trace-ID` header, `application_name` | always |
| Metrics | `GET /metrics`, Prometheus text format | `METRICS_ENABLED=true` |
| Spans | OTLP over HTTP to a collector or Langfuse | `OTEL_EXPORTER_OTLP_ENDPOINT` and the optional package |

No signal contains question text, answers, passwords, tokens, query strings or SQL parameters.
Spans and metric labels carry names, roles, sizes, durations and outcomes only. A test checks
that a model span does not contain the prompt.

## Trace ids

The API assigns a 32 hexadecimal character trace id to every request. If the caller sends a valid
W3C `traceparent` header, its trace id is used, so a trace that starts in a gateway continues
here. The id is returned as `X-Trace-ID` (the request id stays in `X-Request-ID`).

It follows the work:

* **API**: bound to the logging context, so every record of the request has `trace_id`.
* **Agents**: runs of both frameworks execute in the request's context, and tool calls run in
  worker threads that inherit it. Records written by the frameworks' own libraries pass through
  the same processors and carry the id too.
* **Database**: each scoped transaction sets `application_name` to
  `marketplace-api trace=<id>` (transaction local, so it never leaks to another request). The
  name shows in `pg_stat_activity` and in the server log with `log_line_prefix = '%m [%p] %a '`.

## Logs

Events written by the API (selection):

| Event | Level | Fields |
|---|---|---|
| `request` | info | method, path (no query string), status, duration_ms |
| `copilot_run` | info | run_id, framework, mode, status, duration_ms |
| `startup_check` | info, warning or error | check, ok, detail |
| `slow_query` | warning | duration_ms, statement (first 160 characters) |
| `query_timeout`, `database_unavailable`, `database_pool_exhausted` | warning or error | path or error type |
| `embedding_model_unavailable` | warning | error_type |
| `unhandled_exception` | error | error_type, stack trace |

## Metrics

Enable with `METRICS_ENABLED=true`. When `METRICS_TOKEN` is set, the request needs
`Authorization: Bearer <token>`. In production the token is required (16 characters or more) and
the API refuses to start without it. The endpoint is not part of the OpenAPI document.

| Metric | Type | Labels |
|---|---|---|
| `http_requests_total` | counter | method, route (template, for example `/api/v1/reviews/{review_id}`), status |
| `http_request_seconds` | histogram | method, route |
| `copilot_runs_total` | counter | framework, mode, status |
| `copilot_run_seconds` | histogram | framework |
| `llm_calls_total` | counter | model, outcome |
| `llm_tokens_total` | counter | model, direction (`in` or `out`) |
| `llm_call_seconds` | histogram | model |
| `tool_calls_total` | counter | tool, outcome |
| `tool_call_seconds` | histogram | tool |
| `copilot_runs_running`, `copilot_runs_waiting` | gauge | none |
| `db_pool_checked_out` | gauge | none |
| `response_cache_entries` | gauge | none |

Requests that match no route share the label `route="unmatched"`, so scanning the API does not
create new series. Counters live in process memory and reset on restart, as Prometheus expects.
With more than one worker process, each process reports its own values.

A scrape configuration:

```yaml
scrape_configs:
  - job_name: marketplace-api
    metrics_path: /metrics
    authorization: { type: Bearer, credentials_file: /run/secrets/metrics_token }
    static_configs: [{ targets: ["localhost:8080"] }]
```

## Spans

Spans exist for each HTTP request (`http.request`), each Copilot run (`copilot.run`), each model
call made by the shared pipeline (`llm.chat`, with token counts) and each agent tool
(`tool.run_metric_query`, `tool.run_guarded_sql`, `tool.search_reviews`, and so on). They are
created through the OpenTelemetry API, which does nothing when no SDK is installed.

To export them, install the SDK and exporter in the API environment and set the endpoint:

```
uv sync --package marketplace-api --extra tracing
OTEL_EXPORTER_OTLP_ENDPOINT=http://localhost:4318      # a collector, or Langfuse (below)
OTEL_SERVICE_NAME=marketplace-copilot-api              # optional
```

`/v1/traces` is appended to the endpoint. Headers such as authentication use the standard
`OTEL_EXPORTER_OTLP_HEADERS` variable. If the packages are missing or the endpoint is wrong, the
API logs `tracing_unavailable` or the export error and keeps serving.

Google ADK emits its own OpenTelemetry spans for agent and model steps when an SDK is configured
in the process, so ADK runs show those spans under `copilot.run`. LangGraph runs show the
pipeline and tool spans of this project; the graph nodes are visible in the trace panel of the
application (the normalized trace), which both frameworks produce.

## Langfuse (optional)

Langfuse shows traces of model calls with latency and token counts. It is a separate service and
is not required.

1. Put the secrets into `.env` (generate each with `openssl rand -hex 32`):
   `LANGFUSE_NEXTAUTH_SECRET`, `LANGFUSE_SALT`, `LANGFUSE_ENCRYPTION_KEY`, `LANGFUSE_DB_PASSWORD`,
   `LANGFUSE_CLICKHOUSE_PASSWORD`, `LANGFUSE_MINIO_PASSWORD`, `LANGFUSE_REDIS_PASSWORD`.
2. Start it: `docker compose -f infra/docker-compose.langfuse.yml --env-file .env up -d --wait`.
3. Open `http://localhost:3000`, create an account, an organization and a project, then create an
   API key pair in the project settings.
4. Point the API at it. The OTLP endpoint is `http://localhost:3000/api/public/otel`, and the
   authorization header is the Basic encoding of `public_key:secret_key`:

```
OTEL_EXPORTER_OTLP_ENDPOINT=http://localhost:3000/api/public/otel
OTEL_EXPORTER_OTLP_HEADERS="Authorization=Basic <base64 of public:secret>"
```

5. Restart the API and ask the Copilot a question. The trace appears in the project within a
   few seconds.

The compose file was written from the documentation of the Langfuse project and was not started
on the machine that produced this repository, because no container runtime was available there.
Compare it with the upstream self-hosting file before relying on it. The prompts of a question
are not sent: spans carry names and counts only (see "Signals").
