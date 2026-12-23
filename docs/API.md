# API reference

Base path: `/api/v1`. The interactive OpenAPI documentation is served at `/docs` and `/redoc`
outside production. Errors use RFC 7807 problem details (`application/problem+json`) with the
fields `type`, `title`, `status`, `detail`, `instance` and `request_id`.

Run the API with `make api` (default `http://127.0.0.1:8080`). Create the demo accounts with
`make db-seed` after `make data-load`.

## Authentication flow for clients

1. `POST /auth/login` with `{"email", "password"}` returns `{"access_token", "token_type",
   "expires_in"}` and sets the refresh cookie.
2. Send `Authorization: Bearer <access_token>` on every request. Keep the token in memory only.
3. Before the token expires (or after a `401`), call `POST /auth/refresh` with credentials
   included and the header `X-CSRF-Protection: 1`. The response carries a new access token and a
   rotated refresh cookie.
4. `POST /auth/logout` (same header) revokes the session.

Reusing an already rotated refresh token revokes the whole session family, so a client must
never send two refresh requests with the same cookie at the same time.

## Endpoints

| Method and path | Permission | Description |
|---|---|---|
| `GET /health/live` | none | Liveness probe |
| `GET /health/ready` | none | Readiness probe (database and schema). `checks.llm` reports the model server (`up`, `down`, `unchecked`) and never decides readiness |
| `GET /metrics` | optional bearer token | Prometheus text format; 404 unless `METRICS_ENABLED=true`; not in the OpenAPI document (`docs/OBSERVABILITY.md`) |
| `POST /auth/login` | none | Sign in. Rate limited, with progressive backoff |
| `POST /auth/refresh` | refresh cookie and CSRF header | Rotate the refresh token, issue an access token |
| `POST /auth/logout` | refresh cookie and CSRF header | Revoke the session |
| `GET /auth/me` | any signed-in user | Profile and permissions |
| `GET /me/data-scope` | `analytics:read` | Row counts visible to the caller (Row Level Security) |
| `GET /analytics/kpis` | `analytics:read` | Headline metrics with change versus previous period and year, and sparklines |
| `GET /analytics/revenue/timeseries` | `analytics:read` | Metric by day, week or month, moving average, year-over-year comparison |
| `GET /analytics/revenue/by-category`, `/by-state`, `/by-payment`, `/installments` | `analytics:read` | Breakdowns with shares |
| `GET /analytics/orders/funnel`, `/orders/heatmap` | `analytics:read` | Order stages and weekday by hour |
| `GET /analytics/customers/cohorts`, `/customers/new-vs-repeat` | `analytics:read` | Retention cohorts and new versus repeat customers |
| `GET /analytics/delivery/summary`, `/delivery/distribution`, `/delivery/by-state` | `analytics:read` | Delivery performance |
| `GET /analytics/delivery/insights` | `analytics:read` | Gap between delivery and estimated date (histogram), review score by size of the gap, delivery time quartiles per state |
| `GET /analytics/customers/by-state`, `/customers/orders-distribution` | `analytics:read` | Customers per state with repeat rate; customers by number of orders |
| `GET /analytics/sellers/top`, `/sellers/pareto` | `analytics:read` | Seller ranking (`with_trend=true` adds a GMV series per seller) and revenue concentration |
| `GET /analytics/forecast` | `analytics:read` | Monthly ETS forecast with 80 and 95 percent intervals |
| `GET /reviews/search` | `reviews:search` | Hybrid full text and vector search with highlights |
| `GET /reviews/topics`, `/reviews/sentiment-trend` | `analytics:read` | Topic sizes and sentiment over time |
| `PATCH /me/profile` | any signed-in role | Change the display name (nothing else) |
| `POST /auth/password` | any signed-in role | Change the password with the current one; closes the sessions on other devices and keeps the current one; wrong password 403, audited. Under `/auth` because the refresh cookie is scoped to that path |
| `GET /copilot/status` | `copilot:use` | Whether the model server answers and how busy the queue is. A down server does not affect any other endpoint. Chat and compare answer `503 llm-unavailable` (`Retry-After: 15`) while it is down |
| `GET /copilot/examples` | `copilot:use` | Example prompts for the caller's role (hand written, not the golden set) |
| `GET /lab/status`, `GET /lab/runs`, `GET /lab/runs/{id}`, `GET /lab/runs/{id}/failures` | `lab:use` | Stored benchmark runs, accuracy by category, latency, and failing runs with checks, trace and (when the golden set exists) question and expected values |
| `POST /lab/runs`, `GET /lab/jobs/{id}` | admin / `lab:use` | Start a small benchmark run as a background job (409 without the golden set or while one runs, 503 without the model server); follow its output |
| `GET /admin/audit-log` (filters: `action` repeated, `actor_id`, `date_from`, `date_to`, `before_id`) and `GET /admin/audit-log.csv` | `audit:read` | Audit log viewer and an audited, formula-safe CSV export |
| `GET /admin/system` | `audit:read` | Health of the database, model server and embedding model, and the read-only model and retrieval settings |
| `GET /reviews/score-distribution` | `analytics:read` | Written reviews per star rating for the filters |
| `POST /reviews/{review_id}/translate` | `reviews:search` | Machine translation of one review with the local model, always labeled `machine_translated`. 404 outside the caller scope, 503 when the model is down, per user rate limit (`TRANSLATE_RATE_PER_MINUTE`) |
| `GET/POST /me/saved-views`, `DELETE /me/saved-views/{id}` | `analytics:read` | Named dashboard filters of the caller (`app.saved_views`). Keys are validated, at most 50 per user, another user's view answers 404 |
| `GET /reviews/{review_id}` | `reviews:search` | One review (404 outside the caller scope) |
| `GET /meta/filters` | `analytics:read` | Valid filter values, default range, metric catalogue |
| `GET /public/stats` | none | Dataset-wide counts for the marketing site (cached, rate limited) |
| `POST /public/contact` | none | Contact form of the marketing site: stored in `app.contact_requests`, honeypot field, `CONTACT_RATE_LIMIT` per address (default 5 per hour), 201 `{"status": "received"}` |
| `GET /exports/metrics.csv`, `/exports/reviews.csv` | `data:export` | Audited CSV exports |
| `POST /copilot/chat` | `copilot:use` | Ask the copilot; streams typed server sent events (`docs/COPILOT_API.md`) |
| `POST /copilot/compare` | `copilot:use` | Run LangGraph and ADK one after the other on one message |
| `GET /copilot/conversations`, `/copilot/conversations/{id}` | `copilot:use` | Own conversations and messages |
| `GET /copilot/runs/{run_id}` | `copilot:use` | A run with its normalized trace (owner or admin) |
| `POST /copilot/runs/{run_id}/feedback` | `copilot:use` | Thumbs up or down with a reason |
| `GET /admin/users` | `users:manage` | List users |
| `POST /admin/users` | `users:manage` | Create a user |
| `PATCH /admin/users/{user_id}` | `users:manage` | Change role, seller scope, name or status |
| `GET /admin/audit-log` | `audit:read` | Read the audit log (`limit`, `before_id`, `action`) |

Lab endpoints are added in a later phase and follow the same conventions: a permission
dependency plus the scoped database session.

## Errors and correlation

Every response has `X-Request-ID` and `X-Trace-ID` (a valid W3C `traceparent` request header sets
the trace id). Problem types that report a dependency or a limit:

| Status | Problem type | Meaning | Client action |
|---|---|---|---|
| 429 | `rate-limited`, `copilot-rate-limit` | A rate limit was reached | Wait for `Retry-After` |
| 503 | `llm-unavailable` | The model server does not answer (Copilot only) | Retry after 15 s; dashboards still work |
| 503 | `copilot-busy` | The queue for the model server is full | Retry after 10 s |
| 503 | `database-unavailable`, `dependency-unavailable`, `busy` | The database cannot be reached, a connection was lost, or the connection pool is exhausted | Retry after 5 s |
| 504 | `query-timeout` | A statement ran longer than `DB_STATEMENT_TIMEOUT_MS` | Narrow the filters |

## Common query parameters (analytics and reviews)

| Parameter | Meaning |
|---|---|
| `date_from`, `date_to` | Inclusive range. Missing ends default to the data visible to the caller |
| `state` | Customer state, two letters, repeatable (`state=SP&state=RJ`) |
| `category` | English product category, repeatable |
| `seller_id` | Seller, repeatable |
| `compare` | `none`, `previous_period` or `previous_year` (time series) |

`GET /meta/filters` lists the valid values and a `default_range` (the months with at least 10
percent of the peak monthly order volume), which dashboards should use as the initial range.
Filters a view cannot honor return a 422 problem, or `available: false` for a KPI.

## Caching and conditional requests

Analytics responses carry an `ETag`, `Cache-Control: private, no-cache` and `X-Cache: hit|miss`.
Send `If-None-Match` to receive `304`. The server keeps responses for `ANALYTICS_CACHE_TTL_SECONDS`
(default 60). Cache keys contain the caller scope: a seller never receives a response computed for
another seller, while roles that see all rows share entries.

## Review search

`GET /reviews/search?q=...` fuses full text rank (Portuguese configuration) and vector similarity
with reciprocal rank fusion (k = 60). `mode` is `hybrid`, `keyword` or `semantic`. When the
embedding model or stored vectors are missing, hybrid falls back to keywords and reports
`mode_used` and `degraded_reason`; `semantic` returns 503. Highlights use the characters ⟦ and ⟧
around matches. Review text is untrusted, so clients must escape it before inserting the markers.

## Exports

CSV cells that start with `=`, `+`, `-`, `@`, tab or carriage return are prefixed with an
apostrophe. Every export writes a `data_export` audit entry with the dimensions, metrics, filter
names and row count (never the data).

## Adding an endpoint

* Declare access with `Depends(require_permission(Permission.X))`.
* Use `get_scoped_db` for any query on warehouse or review data, so the transaction carries the
  caller scope and Row Level Security applies. Use `get_db` only for accounts, tokens and the
  audit log.
* Document error responses with `problem_responses(...)`.
* Parameterless `GET` endpoints are checked automatically by the seller isolation test in
  `tests/api/test_rls.py`.
