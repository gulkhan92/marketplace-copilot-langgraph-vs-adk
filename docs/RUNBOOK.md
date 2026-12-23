# Runbook

Procedures for operating and troubleshooting the Marketplace Intelligence Copilot. Each section
starts with the symptom, then the cause to check, then the fix. Commands run from the repository
root unless a directory is given.

Procedures marked "checked" were run against the local stack while this document was written.
The complete runbook has not yet been followed from start to finish on a second, clean machine;
that step remains part of the release checklist.

## 1. First look

| Check | Command | Healthy result |
|---|---|---|
| Process is running | `curl -s localhost:8080/api/v1/health/live` | `{"status":"ok", ...}` |
| Dependencies | `curl -s localhost:8080/api/v1/health/ready` | `200` with `checks.database` `ok`, `checks.schema` `migrated` |
| Model server | the `llm` entry of the same response | `up` (or `unchecked` for stand-in models) |
| Copilot status (signed in) | `GET /api/v1/copilot/status` | `available: true` |
| Metrics (when enabled) | `curl -s -H "Authorization: Bearer $METRICS_TOKEN" localhost:8080/metrics` | Prometheus text |

The readiness endpoint returns `503` only when the database is unreachable or not migrated. A
model server that is down is reported as `llm: down` and leaves the API ready, because
dashboards, reviews and exports do not need it.

The port is `API_PORT` (8080 by default in the settings). Use the value from `.env`.

### Following one request

Every response carries `X-Request-ID` and `X-Trace-ID`. A client may send a W3C `traceparent`
header, and its trace id is then used. The trace id appears:

* in every log line written while the request ran (`trace_id`), including lines written by agent
  code in worker threads;
* in the `application_name` of the database session, as `marketplace-api trace=<id>`, visible in
  `pg_stat_activity` and in the server log when `log_line_prefix` contains `%a`;
* on OpenTelemetry spans when trace export is configured (see `docs/OBSERVABILITY.md`).

To find everything about one failing request, take the id from the response header or from the
error body (`request_id`) and search the log:

```
grep '"request_id": "<id>"' api.log        # JSON logs (production)
grep 'request_id=<id>' api.log             # console logs (development)
```

## 2. The language model server is down

**Symptoms.** The Copilot page shows "The language model server is not reachable" and the Ask
button is disabled. `POST /copilot/chat` and `/copilot/compare` return `503` with the problem
type `llm-unavailable` and `Retry-After: 15`. `GET /health/ready` shows `llm: down`. The API log
has a `startup_check` record for `llm_server` with `ok=false` when it started without the server.
Dashboards, reviews, exports and the Framework Lab pages keep working.

**Check.**

1. `curl -s "$LLM_BASE_URL/models"` (the default is `http://localhost:8000/v1`). A JSON list
   means the server answers.
2. If the connection is refused, the server is not running. If it times out, it is overloaded or
   still loading the model. Loading a model into memory can take a minute.
3. `LLM_BASE_URL` must point at the server and not at the API. Both default to port 8000 in some
   configurations; make sure `API_PORT` and `LLM_PORT` differ.

**Fix.**

```
make llm-up          # starts the model server on the host (Apple Silicon, MLX)
make llm-smoke       # sends one request and one tool call; both must succeed
```

The Copilot page checks again by itself (every 15 seconds while down). The API caches the probe
for `LLM_PROBE_TTL_SECONDS` (10 by default), so recovery is visible within that time and no
restart is needed.

If the server is up but answers slowly, runs end with `run_timeout` after
`COPILOT_RUN_TIMEOUT_SECONDS` (300). Requests wait in a queue of `COPILOT_QUEUE_SIZE` (8); a full
queue returns `503 copilot-busy`. Lower the load or raise the limits only if the hardware allows.

## 3. The embedding model is not loaded

**Symptoms.** Review search in `hybrid` or `semantic` mode returns keyword results only, or an
error that semantic search is unavailable. The log has `embedding_model_unavailable` with the
error type. English questions to the Copilot may find no reviews, because Portuguese reviews are
matched through the embedding.

**Cause.** The model named by `EMBEDDING_MODEL` (BAAI/bge-m3 by default) is not downloaded, there
is no network on first use, or memory is short. After a failed load the API does not retry for
five minutes, so a missing model does not slow every request.

**Fix.**

1. Download the model once while online: `uv run --extra nlp --package marketplace-data python -c "from sentence_transformers import SentenceTransformer as S; S('BAAI/bge-m3')"`.
2. Restart the API to retry at once, or wait five minutes.
3. To run without semantic search on purpose, set `SEARCH_EMBEDDINGS=off`. Keyword search then
   serves every request and nothing is logged as a failure.

The review vectors in the database are computed by `make data-embed`. If `rag.review_chunks` has
rows with a null `embedding`, run that target again; it only embeds the missing rows.

## 4. The database

### 4.1 The API cannot reach the database

**Symptoms.** `GET /health/ready` returns `503` (`not-ready`). Data endpoints return `503` with the
problem type `dependency-unavailable` (connection refused) or `database-unavailable` (connection lost). A production start stops with `Startup checks failed:
database`. In other environments the start continues and logs `startup_check ... ok=false`.

**Check.**

```
bash infra/scripts/native_postgres.sh status     # native PostgreSQL
docker compose --env-file .env -f infra/docker-compose.yml ps    # containers
psql "postgresql://app_user:$APP_USER_PASSWORD@$POSTGRES_HOST:$POSTGRES_PORT/$POSTGRES_DB" -c 'select 1'
```

**Fix.** Start the database (`make db-native` or `make db-up`), confirm `POSTGRES_HOST`,
`POSTGRES_PORT` and the passwords in `.env`, and restart the API. Connections wait at most
`DB_CONNECT_TIMEOUT_SECONDS` (5) and a pooled connection at most `DB_POOL_TIMEOUT_SECONDS` (10).
When the pool is exhausted the API answers `503 busy` with `Retry-After: 5` instead of hanging.

### 4.2 Migrations

The schema is managed by Alembic, run as the `app_owner` role.

```
cd apps/api
uv run alembic current            # revision the database is at
uv run alembic heads              # revision the code expects
uv run alembic upgrade head       # apply what is missing
```

`make db-migrate` also creates the agent checkpoint tables (`lg` and `adk` schemas).

Properties that are tested (`tests/test_migrations.py`, checked):

* `upgrade head` is a no-op when the database is already current. Running it twice is safe.
* The newest revision can be stepped back (`downgrade -1`) and forward again. The schema afterwards
  is identical, and the warehouse data is untouched.
* A full `downgrade base` followed by `upgrade head` rebuilds an empty schema (the test suite does
  this at the start of every run).

Symptoms and fixes:

| Symptom | Cause | Fix |
|---|---|---|
| `ready` says "The database schema is not migrated." | `app.roles` is empty or missing | `make db-migrate`, then `make db-seed` for the demo users |
| Alembic fails with "password authentication failed" | `APP_OWNER_PASSWORD` differs from the one the database was created with | Use the password from the first start, or recreate the volume (`make db-down`, remove the volume, `make db-up`) |
| Alembic reports a revision it cannot find | The database was migrated by newer code | Check out the matching version, or `downgrade` from the newer checkout first |
| Migration stopped half way | The failure happened inside a transaction, which Alembic rolls back | Fix the cause and run `upgrade head` again |

Take a backup before a downgrade that is not `-1`: `pg_dump -Fc -U postgres "$POSTGRES_DB" > backup.dump`.

### 4.3 Dashboards show old numbers

The unrestricted analytics views are materialized and are refreshed by the data load steps
(`make data-load`, `make data-sentiment`, `make data-topics`). After loading data by any other
route, run:

```
psql ... -c 'SELECT sec.refresh_analytics()'
```

The API also caches responses for `ANALYTICS_CACHE_TTL_SECONDS` (60); restart the API to clear
the cache at once.

### 4.4 Slow or cancelled queries

* Statements slower than `SLOW_QUERY_MS` (500) are logged as `slow_query` with the first 160
  characters of the statement and its duration. Parameters are never logged.
* A statement that runs longer than `DB_STATEMENT_TIMEOUT_MS` (30000) is cancelled by the server
  and the API answers `504` (`query-timeout`). Narrow the filters. If it happens on a normal
  dashboard, run `cd apps/api && POSTGRES_DB=<db> uv run python -m perf.explain` to see the plans.
* To see what the database is doing now:

```
SELECT pid, application_name, state, now() - query_start AS running, left(query, 80)
FROM pg_stat_activity WHERE application_name LIKE 'marketplace-api%' ORDER BY running DESC;
```

The `trace=` part of the name leads back to the request in the API log.

## 5. Sign-in problems

| Symptom | Cause | Fix |
|---|---|---|
| `429` on login | More than `LOGIN_RATE_LIMIT` (10 per minute) from one address | Wait for `Retry-After`. For automated tests raise the limit |
| `401` after three wrong passwords, with a growing delay | Per account backoff (2 s, doubling, capped at 15 min) | The delay is held in memory; restarting the API clears it |
| Signed out every few minutes | The refresh cookie is not sent | Check `CORS_ORIGINS` contains the exact origin of the web app, and `COOKIE_SECURE=false` on plain HTTP in development |
| `403` for a page that should be allowed | The role lacks the permission | See the matrix in `docs/SECURITY.md`. Role changes apply immediately |

## 6. Rate limits and the Copilot queue

| Response | Meaning | Action |
|---|---|---|
| `429 copilot-rate-limit` | One account sent more than `COPILOT_RATE_PER_MINUTE` (20) questions in a minute | Wait for `Retry-After` |
| `503 copilot-busy` | The queue for the single model server is full | Retry shortly; see section 2 for throughput |
| `queue_timeout` event | A run waited more than `COPILOT_QUEUE_TIMEOUT_SECONDS` (60) | Retry, or reduce concurrent users |
| `run_timeout` event | A run exceeded `COPILOT_RUN_TIMEOUT_SECONDS` (300) | Retry with a narrower question; check the model server speed |

## 7. Logs, metrics and traces

* Logs are JSON when `APP_ENV=production` and text otherwise. Levels: `LOG_LEVEL`.
* Logs never contain question text, passwords, tokens, query strings or SQL parameters.
* Metrics: set `METRICS_ENABLED=true` and, in production, `METRICS_TOKEN` (16 characters or more).
* Traces: set `OTEL_EXPORTER_OTLP_ENDPOINT`. Details and the Langfuse setup are in
  `docs/OBSERVABILITY.md`.

## 8. Recovery checklist after a restart

1. Database up and migrated: `curl .../health/ready` returns `200`.
2. Model server up: `llm: up` in the same response.
3. Sign in as the analyst demo user and open the Overview page: KPIs load.
4. Open the Copilot page: no "not reachable" banner, and one example question returns an answer.
5. `make test` passes (for a development machine).
