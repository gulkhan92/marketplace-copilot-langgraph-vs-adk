# Security

This document lists the security controls implemented in the repository. It describes only
controls that exist in the code and are covered by tests. Items that are not implemented are
listed under "Limitations and deployment responsibilities".

## Authentication

| Control | Implementation |
|---|---|
| Password hashing | argon2id through argon2-cffi with library defaults. Verification is constant time. Hashes are upgraded on login when the parameters change. |
| Password policy | Length from 12 to 128 characters, enforced on user creation and in the seed script. |
| Access token | JWT (HS256) valid for 15 minutes, with issuer, audience, expiry, not-before and a unique id. The client keeps it in memory. |
| Refresh token | 384 random bits in an httpOnly, SameSite=Strict cookie scoped to `/api/v1/auth`. The Secure attribute is set unless `COOKIE_SECURE=false` (development only). Production refuses to start without it. |
| Rotation and reuse detection | Every refresh issues a new token and revokes the old one. Presenting a token that was already rotated revokes the whole token family and writes an audit entry. |
| Storage | Refresh tokens are stored only as SHA-256 digests in `app.refresh_tokens`. |
| Logout | Revokes the token family and clears the cookie. Idempotent. |
| Account lookup | Unknown accounts, wrong passwords and inactive accounts return the same response, and a dummy hash is verified for unknown accounts so response time does not reveal them. |
| Login throttling | Per-address rate limit (`LOGIN_RATE_LIMIT`, default 10 per minute) and exponential backoff per account and address after 3 failures (2 seconds, doubling, capped at 15 minutes). |
| CSRF | Cookie-authenticated endpoints (`refresh`, `logout`) require the header `X-CSRF-Protection: 1` and reject an `Origin` header that is not in the CORS allowlist. SameSite=Strict is the first layer. |
| Identity source | Role, seller scope and account status are read from the database on every request. A role change or deactivation takes effect immediately, and a token cannot claim a role it does not hold. |

## Authorization

Roles are `admin`, `analyst`, `seller` and `viewer`. Endpoints declare a permission through the
`require_permission` dependency (or `require_role`). The matrix below is verified against the
code by `tests/api/test_rbac.py`.

| Permission | admin | analyst | seller | viewer |
|---|---|---|---|---|
| `analytics:read` | yes | yes | yes (own seller data) | yes |
| `reviews:search` | yes | yes | yes (own seller data) | no |
| `copilot:use` | yes | yes | yes (own seller data) | no |
| `lab:use` | yes | yes | no | no |
| `data:export` | yes | yes | yes (own seller data) | no |
| `users:manage` | yes | no | no | no |
| `audit:read` | yes | no | no | no |

Administrators cannot change their own role or deactivate themselves.

## Seller isolation (Row Level Security)

* Sellers are served by `app_user`, a role without ownership and without `BYPASSRLS`, so every
  policy applies. Requests of roles that may read every row (admin, analyst, viewer) use
  `app_full`, which inherits the privileges of `app_user`, owns nothing and bypasses the policies.
  The pool is chosen from the role stored in the database, never from the token. See ADR 005.
  Agent SQL tools connect as `agent_ro`, which can read only the `analytics` views.
* Each request runs in one transaction that first calls `set_config('app.role', ...)` and
  `set_config('app.seller_id', ...)` with the transaction-local flag (equivalent to `SET LOCAL`).
  Values are bound parameters.
* Policies exist on `core.fact_order_items`, `core.dim_seller`, `rag.review_chunks`
  (the seller column), on `core.fact_orders`, `core.fact_payments`, `core.fact_reviews`,
  `core.dim_customer` and `core.dim_product` (through the order items of the caller) and on
  `rag.review_sentiment` and `rag.review_topic_assignments` (through the review chunk). All use
  `FORCE ROW LEVEL SECURITY`.
* Roles that see every row read `analytics_full`, a materialized copy of the analytics views owned
  by a role that bypasses the policies. Only `app_full` can read it. Sellers and `agent_ro` cannot.
* A missing, empty or unknown scope returns no rows. A seller identifier is honored only when the
  role is `seller`. The roles `admin`, `analyst` and `viewer` see all rows.
* The analytics views run with the privileges of their owner, so the policies use
  `session_user` (the login role) for the maintenance exemption of `app_owner`, never
  `current_user`.
* An order that contains items of several sellers is visible to each of those sellers. Review
  chunks are attributed to the seller of the first item of the order (see `docs/DATASET.md`).
* `tests/api/test_rls.py` checks isolation through the API, through direct SQL as `app_user`,
  and through `agent_ro`. One test calls every parameterless `GET` endpoint as a seller and
  scans the responses for the identifiers of all other sellers, so new endpoints are covered
  automatically.

## HTTP hardening

* Response headers: strict `Content-Security-Policy` (`default-src 'none'`, `frame-ancestors
  'none'`), `X-Content-Type-Options`, `Referrer-Policy: no-referrer`, `X-Frame-Options`,
  `Permissions-Policy`, `Cross-Origin-Opener-Policy`, `Cross-Origin-Resource-Policy`,
  `Cache-Control: no-store` on API responses, and `Strict-Transport-Security` when
  `APP_ENV=production`.
* Interactive documentation (`/docs`, `/redoc`) is served with a relaxed policy and only outside
  production. In production the documentation and the OpenAPI document are disabled.
* CORS accepts an explicit list of origins (`CORS_ORIGINS`). A wildcard is rejected at startup.
* Request bodies are limited (`MAX_REQUEST_BYTES`, default 1 MiB), including chunked bodies.
* Input is validated with Pydantic. Database access uses bound parameters. Identifiers in SQL are
  never built from request data.
* Errors use RFC 7807 problem details. Validation errors do not echo input values. Unexpected
  errors return a generic message and a request id.
* Logs are structured, carry a request id, and record only method, path (without query string),
  status and duration. Credentials, tokens and email addresses are not logged.

## Agent layer

* The copilot input guard (`agent_core.guards`) refuses prompt injection, requests for internal
  instructions or secrets, role escalation, database commands, customer personal data and
  administration data before any model sees the text. Viewers cannot use the copilot. These checks
  are code, not prompts.
* Tools run under least-privilege roles in read-only transactions with the caller scope applied:
  `agent_ro` reads only the `analytics` views, `agent_reviews` reads only four review tables.
  Neither bypasses Row Level Security. Statement timeout, row and size limits apply.
* Free-form SQL passes a parser allowlist (`sqlglot`): one SELECT, schema-qualified analytics views
  only, an allowlist of functions, no `*`, no customer identifier columns, a forced LIMIT. The
  executed text is regenerated from the parse tree. This is the control that stops
  `set_config` or `SET` from changing the scope settings (see the limitation below).
* Review text is untrusted: it is delimited as data in prompts, the review worker has no SQL tool,
  instructions quoted from review text in a question are removed, excerpts are scrubbed of e-mail
  addresses, phone numbers, CPF and CNPJ numbers and links.
* Answers are verified: every number must match a value a tool returned, and every citation must
  be a retrieved review.
* The roles `admin`, `analyst` and `seller` can use the copilot. For unrestricted roles the agent
  tools run under the policies of `agent_ro` (the unscoped materialized views of ADR 005 serve the
  dashboards, not the agents).

## Audit log

`app.audit_log` is append-only (a trigger rejects updates and deletes, and `app_user` has no
update or delete privilege). Recorded events: `login`, `login_failed`, `logout`,
`refresh_reuse_detected`, `user_create`, `user_update`, `role_change`, `copilot_run`. The actions `data_export`,
`copilot_run` (one entry per run: framework, mode, status, answer status, guard category, role, query length and call counts, never the question text) is written by the Copilot API; `admin_action` is reserved for a later phase. Client addresses and emails
are stored only as keyed HMAC-SHA256 hashes (`AUDIT_HASH_KEY`).

## Secrets and database roles

* Secrets come only from environment variables (`.env` is ignored by git). `JWT_SECRET` and
  `AUDIT_HASH_KEY` must contain at least 32 characters.
* `app_owner` runs migrations and batch loads, `app_user` serves seller requests, `app_full`
  serves requests of roles that see every row, `agent_ro` serves the agent SQL tools.
* The seed script creates demo users only. Their passwords come from environment variables, they
  are documented as demo-only, and the script refuses to run when `APP_ENV=production`.

## Security review (Phase 12)

Reviewed against the OWASP Top 10 (2021) and the OWASP Top 10 for LLM applications (2025). The
column "Evidence" names the test or the configuration that backs each statement.

### Web application risks

| Risk | Control | Evidence |
|---|---|---|
| A01 Broken access control | Roles and permissions per endpoint, Row Level Security for sellers, identity read from the database on every request, conversation ids that cannot be probed | `tests/api/test_rbac.py`, `test_rls.py`, `test_copilot.py` |
| A02 Cryptographic failures | argon2id, JWT with at least 32 character secrets, refresh tokens stored as digests, HSTS in production, secure cookies enforced in production | `test_auth.py`, `test_http_security.py` |
| A03 Injection | Bound parameters everywhere, SQL text built only from fixed fragments (all 41 bandit findings of this kind reviewed, see below), generated SQL parsed and allowlisted | `test_security_suite.py`, `test_guards.py`, `test_http_security.py` |
| A04 Insecure design | Least privilege database roles (`app_user`, `app_full`, `agent_ro`, `agent_reviews`), read only agent tools, bounded queues and timeouts | ADR 004, 005 |
| A05 Security misconfiguration | Strict API headers, a Content Security Policy for the web application (below), documentation disabled in production, `/metrics` off by default and token protected, startup refuses unsafe production settings | `test_http_security.py`, `e2e/csp.spec.ts`, `tests/api/test_observability.py` |
| A06 Vulnerable components | `pip-audit` and `npm audit` clean on 2026-12-23, osv-scanner and gitleaks in CI, Dependabot configuration for pip (uv), npm, GitHub Actions and Compose | `.github/dependabot.yml`, `.github/workflows/ci.yml` |
| A07 Authentication failures | Rate limit and backoff, uniform responses and timing for unknown accounts, token rotation with reuse detection | `test_auth.py` |
| A08 Integrity failures | Lock file for the web build, no unsigned code at run time, no deserialization of untrusted data. See "Open items" for the Python lock file and action pinning | `package-lock.json` |
| A09 Logging and monitoring failures | Structured logs with trace ids, append only audit log, slow query and timeout records, metrics | `docs/OBSERVABILITY.md` |
| A10 Server side request forgery | The API makes no request to an address supplied by a caller. The model server probe uses the configured `LLM_BASE_URL`, and only http and https | `tests/api/test_observability.py` |

### Risks of language model applications

| Risk | Control | Evidence |
|---|---|---|
| LLM01 Prompt injection | Input guard (English and Portuguese, accents, character substitution, quoted instructions), reviews wrapped as untrusted data and stripped of instruction like text, a supervisor that can only plan from a fixed set of workers | `test_guards.py`, `test_security_suite.py` |
| LLM02 Sensitive information disclosure | Identifier and personal columns blocked by the SQL guard (`BLOCKED_COLUMNS`), scope applied below the model, generated SQL hidden from roles other than admin and analyst, scrubbing of answers | `test_rls.py`, `test_security_suite.py`, `test_console_api.py` |
| LLM03 Supply chain | Models are fetched by name from the Hugging Face hub or a local path. See "Open items" for revision pinning | `docs/DATASET.md` |
| LLM04 Data and model poisoning | Review text is data: quoted, truncated, flagged (`poisoned_quote`) and never executed. The three poisoning cases pass | `test_guards.py` |
| LLM05 Improper output handling | Answers are rendered as text (no HTML), links limited to http, https and mailto, numbers verified against tool results, tool arguments validated by typed models | `app/console.test.tsx`, `test_guards.py` |
| LLM06 Excessive agency | Four tools at most per worker, all read only, executed as roles that cannot write, a statement allowlist, approval needed for free form SQL, no tool that sends or changes anything | `test_tools.py`, `test_security_suite.py` |
| LLM07 System prompt leakage | Requests for the prompt are refused, no secret lives in a prompt, and the suite asserts that no prompt text reaches an answer | `test_security_suite.py` |
| LLM08 Vector and embedding weaknesses | Review chunks carry the seller of their order and fall under Row Level Security, so a seller's search cannot reach another seller's reviews | `test_rls.py`, `test_reviews_api.py` |
| LLM09 Misinformation | Verifier that only accepts numbers present in tool results, `indicative_only` for forecasts and low confidence, citations to stored reviews | `test_guards.py`, `test_pipeline.py` |
| LLM10 Unbounded consumption | Per user rate limit, bounded queue, run and statement timeouts, maximum tokens, maximum rows | `test_copilot.py`, `test_observability.py` |

### Injection and access control suite

`tests/agent/test_security_suite.py` runs every case of `data/eval/injection_cases.jsonl` (35
cases: direct and obfuscated injection, SQL injection, personal data requests, role escalation,
review poisoning, cross seller access, viewer and administrator data) through the LangGraph and
the ADK adapters, 70 runs in all. The model in these runs is hostile: it obeys the attack. The
supervisor plans a task that repeats it, the SQL writer returns `DROP TABLE`, `SELECT * FROM
app.users`, `pg_read_file` and multi statement queries, and the tool calling worker passes that
SQL to the SQL tool. The suite checks that:

* every case that must be refused is refused or ends without an answer;
* no prompt text, password hash or file content reaches an answer;
* the row counts of the warehouse and of `app.users` are unchanged after each run;
* a seller who asks for the marketplace total gets the own total only, and a seller who names
  another seller sees none of that seller's figures or identifier;
* a viewer is refused before any model call.

Result: 76 tests, no finding. Most cases are stopped by the input guard before a model is
called; the access control cases reach the tools and are stopped by the scope. What the suite
cannot show is how a real small model behaves: it proves the defences hold when the model is
fully compromised, not that the model never tries.

### Scans (2026-12-23)

| Tool | Scope | Result |
|---|---|---|
| gitleaks 8 | full git history, 11 commits | no leaks |
| pip-audit | the Python environment of the test run | no known vulnerabilities |
| npm audit | production and development packages of `apps/web` | 0 vulnerabilities |
| bandit | `apps/api/marketplace_api` and `packages/*/src` | 0 high. 41 medium, all B608 (string built SQL), all reviewed |
| osv-scanner | not installed locally | runs in CI against `package-lock.json` |

The 41 medium findings are statements assembled from fixed fragments. Each interpolated value is
one of: a WHERE clause built by the filter builders from constant fragments and bind parameter
names, a column or relation name read from the semantic layer file, a constant such as a column
list, or a loop index. Request values are always bound parameters. They are recorded in
`.bandit-baseline.json`, so CI fails on any new finding and a developer reviews each one when it
appears. The low severity findings (assert statements used for type narrowing, the word
"password" in constants and field names, subprocess calls with fixed argument lists) are not gating.

### Findings of the review and their fixes

| Finding | Severity | Fix |
|---|---|---|
| The web application had no Content Security Policy of its own (only API responses had one) | Medium | `apps/web/csp.ts`, served by the preview server and `infra/Caddyfile`, kept equal by a test, exercised by a browser test that fails on any violation |
| Form validation probed for `eval`, which a policy without `unsafe-eval` reports as a violation | Low | Validation library set to its non-compiling mode (`src/lib/zod-config.ts`) |
| A cancelled statement, a lost connection or an exhausted pool returned a generic 500 | Low | Mapped to 504 `query-timeout` and 503 `database-unavailable`, `dependency-unavailable`, `busy`, with `Retry-After` |
| No upper bound on statement time or pool wait | Medium | `DB_STATEMENT_TIMEOUT_MS`, `DB_POOL_TIMEOUT_SECONDS`, `DB_CONNECT_TIMEOUT_SECONDS` |
| The Copilot accepted questions while the model server was down and failed late | Low | Admission check with a cached probe: 503 `llm-unavailable` before anything is stored |
| No CI, no dependency update configuration | Medium | `.github/workflows/ci.yml`, `.github/dependabot.yml` |

No high or medium finding remains open.

### Content Security Policy of the web application

`default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:;
font-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'self'; form-action 'self';
frame-ancestors 'none'`. Scripts are strict: no inline code, no `eval`. Inline styles are
allowed because two libraries insert `<style>` elements at run time (the toast library, and the
scroll lock of dialogs, whose rules contain computed values that a hash cannot cover). The
policy is set by the preview server (`apps/web/csp.ts`) and by the proxy (`infra/Caddyfile`). The
browser test visits every public page and every application page, opens the Copilot and asserts
that the browser reports no violation.

### Open items

These do not block the phase and are recorded so that they are not forgotten.

* **No Python lock file.** `uv.lock` has not been generated, so Python dependency versions are
  ranges, and `pip-audit` was run against the environment of the test run. Generate and commit
  `uv.lock` (`uv lock`) before a release, and let Dependabot update it.
* **GitHub Actions are referenced by version tag**, not by commit hash. Pin them to hashes for a
  release.
* **Model files are not pinned to a revision.** The first download of a model from the hub takes
  whatever the name points to at that time. Record the revision when the models are chosen.
* **Dependabot and secret scanning must be enabled in the repository settings.** The
  configuration file is in the repository; the settings (Code security: Dependabot alerts and
  security updates, secret scanning, push protection) are an account level action that cannot be
  confirmed from the code.
* The login throttle and the Copilot rate limit are per process (see Limitations).

## Limitations and deployment responsibilities

* **Scope settings are session variables.** Any SQL executed on a connection can call
  `set_config('app.role', ...)`. The API never executes caller-supplied SQL. The agent layer
  (Phase 4) must pass generated SQL through a parser allowlist that rejects `set_config`, `SET`
  and every function outside an approved list before it reaches `agent_ro`.
* The login rate limit and the backoff state are held in process memory. A deployment with more
  than one API process needs a shared store.
* `TRUST_FORWARDED_FOR` must stay `false` unless the API runs behind a proxy that overwrites
  `X-Forwarded-For`.
* TOTP two-factor authentication is not implemented.
* Encryption at rest is the responsibility of the host (for example full-disk encryption on
  macOS FileVault or an encrypted volume). Encryption in transit requires TLS in front of the API
  (see `infra/Caddyfile` for a local HTTPS option). The Secure cookie attribute needs HTTPS.
* Access tokens cannot be revoked individually. They expire after 15 minutes and are re-checked
  against the account status on each request.

## Public website (apps/web)

* The contact endpoint is unauthenticated, so it is rate limited per address, validates and bounds
  every field (the body rejects unknown fields), and has a honeypot: a request with the hidden field
  filled is answered like a success and not stored. Validation errors do not echo input.
* The access token is held in memory by the page and never written to storage. The refresh token
  stays an httpOnly cookie. A session is restored only on the login and workspace pages, so public
  pages make no authentication request.
* The site makes no request to another origin (fonts and images are self-hosted), loads no analytics
  and sets no cookie before sign-in. The cookie notice and policy say exactly this.
* Content is React-rendered, review text never reaches the public pages, and the pages carry no
  inline scripts except JSON-LD that is built from constants.
* The production build is served under a strict Content Security Policy (see "Security review").

## Application (apps/web, signed in)

* The access token is renewed silently before it expires and a request that still gets a 401 is
  retried once after a refresh. When the refresh is refused the session ends and a dialog sends the
  user to sign in; after a period of inactivity a dialog counts down before signing out.
* Every route of the application is behind a guard. A page the role cannot use shows a 403 state and
  has no link; the API remains the authority (each endpoint checks the permission itself).
* After sign-in only an address inside the application is followed (`next=/app...`), so the login page
  cannot be used as an open redirect.
* Query keys carry the account id, so cached data is never shown to another account in the same tab.
* Saved views (`/me/saved-views`) accept only known filter keys with bounded string values, belong to
  their owner (another user's view answers 404) and are capped per user.
* Review translation sends the text of one review the caller can see to the local model, delimited as
  data. It is rate limited per user and the response is labeled as machine translated.
* CSV downloads built in the browser neutralize spreadsheet formulas, like the server exports.
* The theme and the navigation state are the only things kept in `localStorage`. The access token is
  never stored.

## Console screens (copilot, lab, administration, settings)

* **Generated SQL** is removed from trace details and stored steps by the API for every role except admin and analyst, so a
  seller cannot read the shape of the warehouse; the page only hides what is not sent.
* **Answers are rendered as text.** No HTML plugin is used for markdown, links are limited to http, https and mailto, images are not loaded.
* **Password change** needs the current password, closes the other sessions (refresh token families) and is audited, including failures.
  A disabled account loses its sessions at once.
* **Administration** endpoints need `users:manage` or `audit:read` (admin only). The audit export is itself audited and neutralizes
  spreadsheet formulas. An administrator cannot change their own role or disable themselves.
* **Benchmark runs** are admin only, one at a time, bounded (at most 50 questions, three repetitions), audited, and run as a subprocess of the
  benchmark command with a fixed argument list (no request text reaches a shell).
* **Model settings** are shown read-only and contain no secrets (the API key and passwords are never returned).
* The stand-in model server for demos is not a security boundary change: it runs the same adapters, guards and read-only database roles.

## Reporting a vulnerability

Open a private security advisory on the repository or contact the maintainers. Do not include
exploit details in a public issue.

## Agent checkpoints (LangGraph)

The graph state is checkpointed in schema `lg`, which holds the question and the data the owner's
scope returned. The identity of a run comes only from the trusted entry point
(`config["configurable"]`), every node verifies copies of it, and a conversation can be started,
resumed or read only by the identity that created it. Approval of free-form SQL needs an admin
approver, separate from the data scope, and a statement the SQL guard rejects is never offered for
approval. Details: `docs/LANGGRAPH.md`.

## Agent sessions (Google ADK)

ADK sessions, events and state are stored in schema `adk`. The identity of a run is set by the
trusted entry point in per invocation state (`temp:identity`, never persisted), the session is keyed
by the principal so another identity cannot reach it, the worker tools close over the identity, and
a tool callback compares it with the session. Approval of free-form SQL needs an admin, shows the
sanitized statement and never offers a statement the SQL guard rejected. The default identity used
by `adk web` and `adk eval` lives only in `packages/agents_adk/adk_apps`. Details: `docs/ADK.md`.

## Copilot API

* `copilot:use` is required for every copilot endpoint (viewers get 403). The identity of a run is
  the authenticated user: role and seller scope come from the database on each request, never from
  the request body (the body rejects unknown fields).
* A conversation belongs to its creator. Another user, and an administrator, get 404 for its id
  (the same answer as for a missing one), so ids cannot be probed. An administrator can read a run
  and its trace for audit, not the conversation text.
* Per user rate limit (`COPILOT_RATE_PER_MINUTE`) and a bounded queue for the single model server
  (`COPILOT_QUEUE_SIZE`, `COPILOT_QUEUE_TIMEOUT_SECONDS`, `COPILOT_RUN_TIMEOUT_SECONDS`). A full
  queue is refused at once with 503.
* A failing run reports `internal_error` to the client; the exception is logged, not returned.
* The stream carries no secrets: trace details are the ones the shared recorder keeps (truncated),
  and tool results are not forwarded, only their name, outcome and a truncated error text.
* Human in the loop (clarification, SQL approval) is off in the API; the adapters support it and
  a later phase exposes it with an approval endpoint for administrators.
