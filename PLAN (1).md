# Marketplace Intelligence Copilot: LangGraph vs Google ADK

Implementation plan for a full-stack NLP application that doubles as a controlled comparison of LangGraph and Google ADK.

## 1. Objective and deliverables

Build a production-style web platform for a marketplace operations team. Users ask questions in plain language (English or Portuguese) about revenue, delivery performance and customer reviews. A supervisor agent understands and rephrases the query, then assigns tasks to specialist worker agents. The same system is implemented twice, once with LangGraph and once with Google ADK, on the same local model, tools and data, and compared on measured and scored dimensions.

Deliverables:

1. Public corporate website (React) with a prominent Log in button.
2. Authenticated platform: revenue and analytics dashboard with historical data, Review Intelligence, Copilot, Framework Lab, Admin.
3. Two complete multi-agent implementations behind one API contract.
4. Reproducible benchmark harness and an auto-generated comparison report.
5. Public GitHub repository with professional README and docs.

## 2. Engineering rules (apply to every phase)

- Professional wording only. Do not use slang, jokes, emojis, or mentions of AI assistants or tooling brands in code, comments, commit messages, UI copy, documentation or this plan. Write documentation in neutral, precise English.
- Never use the em dash character (Unicode U+2014) anywhere: code, comments, UI text, docs, commit messages. Use a hyphen, comma, colon or parentheses instead. Add a pre-commit check that fails on this character.
- Free technology only. No paid API, no cloud inference, no paid tier of any service. Everything runs locally on an Apple Silicon Mac (M5 Pro). Disable telemetry in every library that offers an option.
- No fabricated trust signals. Do not display certifications, customer logos, testimonials or named people that are not real. Sample content must be labeled "Illustrative scenario". The security page lists only controls that exist in the code.
- Python 3.12, fully typed (pyright or mypy strict on core packages), ruff for lint and format. TypeScript strict mode, ESLint, Prettier.
- Configuration through environment variables (pydantic-settings). No secrets in git. `.env.example` documents every variable.
- Pin and lock all dependencies (uv.lock, pnpm-lock.yaml). Verify the baseline versions in section 3 at the start of Phase 0 and record the exact versions used in `docs/VERSIONS.md`.
- Conventional Commits, small pull requests, one Architecture Decision Record (ADR) per significant choice in `docs/adr/`.
- A clear, professional README is mandatory (see Phase 13).

## 3. Technology stack

| Layer | Choice | Notes |
|---|---|---|
| Language and tooling | Python 3.12, uv, ruff, pytest | ADK 2.x requires Python 3.11 or newer |
| API | FastAPI, Pydantic v2, Uvicorn | SSE for streaming |
| Database | PostgreSQL 17 or 18 with pgvector 0.8.x | Run in Docker (Colima or Docker Desktop personal). Use hnsw.iterative_scan for filtered vector search |
| DB access | SQLAlchemy 2 async + asyncpg, Alembic, psycopg 3 | psycopg 3 is required by the LangGraph Postgres checkpointer. asyncpg is required by ADK DatabaseSessionService |
| Orchestration A | LangGraph 1.2.x, langgraph-checkpoint-postgres, langchain-core, langchain-openai | langchain-openai only as the client to the local OpenAI-compatible server |
| Orchestration B | google-adk 2.x (Python 2.0 GA on May 19, 2026), extras `db` and `eval` | Follow the official ADK 2.0 migration notes. Event and session schemas changed from 1.x |
| LLM | Qwen/Qwen3.5-2B (Apache 2.0), 4-bit MLX build, e.g. `mlx-community/Qwen3.5-2B-OptiQ-4bit` or `mlx-community/Qwen3.5-2B-MLX-4bit` | Selected for the strongest documented tool-calling results in the 2B class and a documented tool parser. Confirmed or replaced by the bake-off in Phase 4 |
| LLM alternates | ibm-granite Granite 4.2 3B, HuggingFaceTB/SmolLM3-3B, google/gemma-4-E2B-it | Benchmarked in Phase 4. Model is switchable by one environment variable |
| LLM serving | mlx-openai-server (MIT) with `--tool-call-parser qwen3_coder`; fallback `mlx_lm.server` | OpenAI-compatible endpoint on the host. MLX uses the Apple GPU and cannot run inside Docker |
| ADK to local model | `LiteLlm(model="openai/<name>", api_base=..., api_key="not-needed")` | Pin LiteLLM to a verified clean version. Versions 1.82.7 and 1.82.8 were compromised in March 2026. Install from the lockfile with hashes |
| Embeddings | BAAI/bge-m3 via sentence-transformers on MPS (1024 dim, multilingual, 8192 tokens, MIT) | Reviews are in Portuguese, so a multilingual model is required. Wrap behind an `EmbeddingProvider` interface |
| Sentiment (offline) | Multilingual Hugging Face sentiment model, e.g. `lxyuan/distilbert-base-multilingual-cased-sentiments-student` | Verify the license on the model card. Batch job, results stored in Postgres |
| Forecasting | statsmodels (Holt-Winters or ETS) | Deterministic tool. The LLM only parameterizes and explains |
| SQL safety | sqlglot | Parse, allowlist and rewrite generated SQL |
| Auth | PyJWT, argon2-cffi, slowapi | Details in Phase 2 |
| Observability | structlog, OpenTelemetry, in-app trace store in Postgres; optional Langfuse (MIT) via a Compose profile | Langfuse self-hosting needs extra services, so keep it optional |
| Frontend | React 19, TypeScript, Vite, React Router, TanStack Query, Tailwind CSS v4, shadcn/ui (Radix), Framer Motion, lucide-react | Fonts: Inter (variable) via @fontsource, self-hosted |
| Charts | Apache ECharts via echarts-for-react | Brazil choropleth uses IBGE GeoJSON |
| Frontend tests | Vitest, Testing Library, Playwright, axe-core | |
| Backend tests | pytest, pytest-asyncio, httpx, testcontainers or Compose | |
| CI | GitHub Actions (free for public repos) | lint, type check, tests, security scans |
| Security tooling | gitleaks, pip-audit, osv-scanner, bandit, npm audit, Dependabot | |
| Images | Unsplash (free license, attribution not required, still record it), self-made inline SVG diagrams | Download assets, never hotlink |

## 4. Architecture

```
Browser (React SPA)
   |  HTTPS, JWT access token, httpOnly refresh cookie
   v
FastAPI  (auth, RBAC, audit, analytics API, copilot API, lab API)
   |-- Analytics service ----------> PostgreSQL (core, analytics views, RLS)
   |-- Review search service ------> PostgreSQL + pgvector + FTS
   |-- Copilot gateway
   |       |-- LangGraph runtime  --> checkpoints in Postgres (schema lg)
   |       |-- Google ADK runtime --> sessions in Postgres (schema adk)
   |       both call: shared tools (agent_core) + local LLM + embeddings
   |-- Benchmark runner -----------> results in Postgres (schema app)
Local LLM server (MLX, host process, OpenAI-compatible, port 8000)
```

Repository layout:

```
repo/
  apps/
    api/                 FastAPI app (routers, services, security, db, migrations)
    web/                 React app (public site + authenticated app)
  packages/
    agent_core/          framework-neutral: schemas, prompts, tools, guards, LLM client, metrics
    agents_langgraph/    LangGraph implementation (adapter only)
    agents_adk/          Google ADK implementation (adapter only)
    benchmark/           harness, scorers, report generator
  data/                  dataset folder (see section 5)
  docs/                  ARCHITECTURE, DATASET, SECURITY, COMPARISON (generated), API, adr/, assets/
  infra/                 docker-compose.yml, init SQL, Caddyfile, scripts
  .github/               workflows, issue and PR templates
  Makefile  README.md  LICENSE  SECURITY.md  CONTRIBUTING.md  .env.example
```

Default ports: Postgres 5432, LLM server 8000, API 8080, web dev server 5173.

## 5. Dataset

### 5.1 Selection and rationale

Primary dataset: **Brazilian E-Commerce Public Dataset by Olist** (real, anonymized marketplace data). It provides orders, line items, payments, delivery timestamps, sellers, products, customers, geography and about 99k reviews with free text. It supports a real revenue and historical analytics dashboard and a real NLP workload (Portuguese review text), which makes the demo behave like a real product.

- Source: https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce (dataset id `olistbr/brazilian-ecommerce`)
- License: CC BY-NC-SA 4.0 (non-commercial, share-alike, attribution required). The project must stay non-commercial and the repository must carry the attribution and license notice in `data/LICENSE-DATA.md`. Do not commit the full raw files. Commit only a small sample (5.6).
- Period: approximately September 2016 to October 2018. Volume is sparse in late 2016 and in the last months of 2018. The validation report must quantify this, and dashboards default to the dense window (expected January 2017 to August 2018) with the full range selectable.
- Approximate sizes: orders 99.4k, order items 112.7k, payments 103.9k, reviews 99.2k, customers 99.4k, sellers 3.1k, products 33k, geolocation about 1M rows. About 41 percent of reviews contain text, all in Portuguese. Never hardcode row counts. The validation script reports actual counts.

Supporting reference data:

- Brazilian state boundaries (GeoJSON) from the IBGE Malhas API (https://servicodados.ibge.gov.br/api/docs/malhas), free to use with attribution to IBGE. Request country level with state subdivision, minimal quality. The API returns IBGE numeric state codes, so add `data/reference/br_state_codes.csv` (IBGE code, UF abbreviation, state name, region) and join in the build script. Verify the exact query parameters in the current API docs.
- Public holidays for annotations: the Python `holidays` package (MIT), country BR. Black Friday is computed as a rule. Annotations are validated against actual spikes in the data before display.

### 5.2 How to download

Option A (scripted, recommended):

1. Create a free Kaggle account and generate an API token (Account settings, API, Create New Token). Save it where the current Kaggle CLI expects it (`~/.kaggle/access_token` for the new token format, or `~/.kaggle/kaggle.json` for the legacy format). Set permissions to 600.
2. Run `make data-download`. This runs `data/scripts/download_dataset.py`, which calls `kaggle datasets download -d olistbr/brazilian-ecommerce -p data/raw/olist --unzip`, then verifies SHA-256 checksums against `data/checksums.sha256` (generated on first successful download and committed).

Option B (manual): download the zip from the Kaggle dataset page in a browser, unzip into `data/raw/olist/`, then run `make data-verify`.

The script is idempotent, prints a clear error with remediation steps when credentials are missing, and never writes credentials to the repository.

### 5.3 Dataset folder

```
data/
  README.md                 data card: sources, licenses, schema, caveats, how to rebuild
  LICENSE-DATA.md           CC BY-NC-SA 4.0 notice, Olist and IBGE attribution
  checksums.sha256
  raw/olist/                (gitignored) 9 original CSV files
  reference/
    br_states.geojson       built from IBGE, with UF property
    br_state_codes.csv
  sample/                   (committed) stratified 3 percent sample in the same CSV schema, used by CI and quick demo mode
  processed/                (gitignored) typed Parquet files, review chunks, topic and sentiment outputs
  semantic/
    metrics.yaml            metric definitions (single source of truth for dashboards and the Analytics agent)
    dimensions.yaml         allowed dimensions, filters and join paths
  eval/
    golden_questions.jsonl  150 questions with expected route and expected facts
    sql_examples.jsonl      question to metric-spec and SQL pairs used as retrieval examples
    intent_examples.jsonl   labeled utterances for the fallback router
    injection_cases.jsonl   prompt injection and access-control probes
  seeds/
    users.csv               demo users and roles (passwords come from environment at seed time)
  scripts/
    download_dataset.py  validate_dataset.py  build_reference.py  build_sample.py
    load_warehouse.py    embed_reviews.py     cluster_reviews.py  score_sentiment.py
    build_eval_sets.py
```

### 5.4 Warehouse model (PostgreSQL)

- Schema `raw`: untouched CSV loaded as text, one table per file.
- Schema `core` (typed star schema): `dim_customer`, `dim_seller`, `dim_product`, `dim_date`, `dim_state`, `fact_orders`, `fact_order_items`, `fact_payments`, `fact_reviews`. Timestamps are local Brazil time (America/Sao_Paulo). Translate product categories to English using the category translation file, without assuming a fixed row count. Handle null categories explicitly as "unknown".
- Schema `analytics`: plain SQL views over `core` that expose business-ready columns (documented with `COMMENT ON`). The dataset is small (about 112k line items), so use views and indexes first, and add materialized views only if a p95 target is missed (cohorts are the likely exception).
- Schema `rag`: `review_chunks` (text, language, order_id, seller_id, state, category, score, created_at, `embedding vector(1024)`, `tsv tsvector` using the Portuguese configuration), `review_topics`, `review_sentiment`, `sql_examples` (embedded), `intent_examples` (embedded).
- Schema `app`: users, roles, refresh_tokens, audit_log, conversations, messages, agent_runs, agent_steps, benchmark_runs, benchmark_results, saved_views, feedback, contact_requests.
- Schemas `lg` and `adk`: tables created by each framework's own setup, kept separate to compare storage footprints.

Indexes: HNSW on `rag.review_chunks.embedding` with `vector_cosine_ops` (m 16, ef_construction 64), GIN on `tsv`, B-tree on date, seller, state, category, order status.

### 5.5 Metric definitions (semantic layer)

Define in `data/semantic/metrics.yaml` with name, label, SQL expression, grain, format, description and tooltip text. Required metrics:

- GMV (sum of item price for orders not canceled or unavailable), net merchandise revenue (delivered orders only), freight revenue, total payment value, orders, items, average order value, items per order, unique customers, new versus repeat customers, repeat rate, installments per order, payment mix.
- Delivery: delivery days, on-time rate (delivered on or before the estimated date), late days, carrier handoff time.
- Reviews: average score, share of 1 and 2 star reviews, written-review rate, sentiment share, top topics.
- Sellers: revenue concentration (Pareto), top sellers, seller on-time rate and score.
- Optional "estimated commission revenue" at a configurable rate (default 10 percent), always labeled "Assumption" in the UI because the source data contains no commission figures.

Dashboards, API endpoints and the Analytics agent must all read from this one file, so numbers shown in charts and in agent answers always agree.

### 5.6 Sample and demo mode

`build_sample.py` creates a stratified 3 percent sample preserving referential integrity (orders with their items, payments, reviews, customers, sellers, products). CI and the `make demo-lite` target use it. The full dataset powers the real demo.

### 5.7 NLP assets generated from the data

- Review chunks and BGE-M3 embeddings for all reviews with text (about 41k).
- Offline sentiment per review, validated against star ratings (report agreement in the data card).
- Topic clusters: MiniBatchKMeans (k about 20) on embeddings, c-TF-IDF keywords per cluster, labels translated to English by the local LLM and reviewed by a human once.
- Embedded few-shot libraries: `sql_examples` and `intent_examples`.

### 5.8 Feature to data map

| Feature | Data used |
|---|---|
| Overview, Revenue, Customers, Delivery, Sellers dashboards | `core` facts and `analytics` views |
| Brazil map | `analytics` by state + `br_states.geojson` |
| Review Intelligence and review worker | `rag` tables |
| Analytics worker | `metrics.yaml` + `analytics` views |
| Forecast worker | monthly revenue series from `analytics` |
| Router fallback | `rag.intent_examples` |
| Benchmarks | `data/eval/*` |

## 6. Agent system design

### 6.1 Roles

- **Supervisor**: (1) guardrail check (scope, injection, access), (2) language detection and rephrasing into a self-contained query, (3) slot extraction (date range, state, category, seller, metric), (4) plan with one or more worker tasks, (5) clarification question when the query is ambiguous. Output is a validated Pydantic `SupervisorPlan`.
- **Analytics worker**: answers numeric questions. Primary path: the LLM selects a metric, dimensions and filters as a structured `MetricQuerySpec`, and a deterministic compiler generates SQL from `metrics.yaml`. Fallback path after two failed attempts: guarded free-form SQL. This design is chosen because a 2B model is unreliable at free-form SQL generation. Both paths are measured.
- **Review worker**: hybrid retrieval (pgvector cosine plus Postgres full-text, merged with reciprocal rank fusion), topic and sentiment lookups, grounded summaries with citations to review ids. Answers in English and quotes Portuguese snippets with a machine translation labeled as such.
- **Forecast worker**: calls the statsmodels forecast tool with horizon and filters, returns the series with intervals, the LLM explains it with an explicit "indicative only" note.
- **Composer** (supervisor side): merges worker results into `FinalAnswer` (markdown, chart specs, citations, follow-up suggestions). Charts are produced deterministically from worker data as `ChartSpec` objects. The LLM never writes chart code.
- **Verifier**: deterministic check that every number in the answer exists in worker data (within tolerance) and every citation id exists. On failure, one repair attempt, then a safe fallback message.

Each worker has at most 4 tools. Small models degrade quickly with long tool lists.

### 6.2 Small-model reliability measures (apply to both frameworks)

- Thinking mode off for routing and tool calls (use `chat_template_kwargs` or the server option where supported). Optional on for the composer, controlled by a config flag.
- Temperature 0 for routing and tools. Fixed seed for benchmarks.
- Every LLM output validated by Pydantic. Up to 2 repair retries with the validation error appended.
- Embedding-based fallback router: kNN over `intent_examples` plus rule checks, used when the plan is invalid after retries. Count and report fallback usage as a metric.
- Short prompts, schema-in-prompt, few-shot examples retrieved from `sql_examples`.
- Context budget limits per worker and truncation rules for tool outputs.

### 6.3 Security of the agent layer

- Identity (user id, role, seller scope) travels with every run and reaches every tool. Tools open DB connections under a read-only role and run `SET LOCAL app.role` and `SET LOCAL app.seller_id`, so Row Level Security (RLS) enforces access even if the model misbehaves.
- Review text is untrusted input. It is delimited and labeled as data in prompts, and the review worker has no SQL tool.
- Guarded SQL: sqlglot parse, single SELECT only, table and view allowlist (`analytics.*`), forced LIMIT, statement timeout 5 s, no functions outside an allowlist.
- Agents never return customer identifiers. Only aggregates and review excerpts without identifiers.
- All runs are written to `app.audit_log` and `app.agent_runs`.

### 6.4 Comparison fairness rules

- Shared `agent_core` holds prompts, schemas, tools, guards, scorers and the LLM client settings. Adapters contain only orchestration code written in each framework's idiomatic style.
- Same model, same server, same tools, same data, same golden set, same temperature and seed.
- Orchestration Mode A (required): supervisor emits a validated plan, the framework executes it (parallel fan-out where tasks are independent).
- Orchestration Mode B (optional stretch): the supervisor LLM chooses workers dynamically through handoff or transfer tools. Report reliability versus Mode A for a 2B model.
- Frameworks run sequentially in benchmarks (single GPU). Latency is measured per run in isolation with warm-up excluded.

## 7. Phased implementation plan

Estimated effort is for one developer. Phases 9 to 11 (frontend) can start after Phase 2 in parallel with Phases 4 to 8.

---

### Phase 0: Foundation and tooling (1 day)

Tasks:
1. Create the repository with the layout in section 4, MIT license for code, `.gitignore`, `.editorconfig`, `.env.example`.
2. Set up uv workspace (Python 3.12), pnpm workspace (Node LTS), Makefile targets: `setup`, `data-download`, `data-verify`, `db-up`, `db-migrate`, `data-load`, `llm-up`, `api`, `web`, `test`, `lint`, `bench`, `demo`, `demo-lite`.
3. `infra/docker-compose.yml`: PostgreSQL with pgvector (image matching the chosen Postgres major version), named volume, healthcheck, init SQL to create extensions, roles (`app_owner`, `app_user`, `agent_ro`) and schemas. Optional Compose profile for Langfuse.
4. LLM serving: install mlx-openai-server, document and script `make llm-up` to launch the selected model on port 8000 with the tool-call parser. Smoke test script that sends a chat completion and a tool-calling request and prints latency and tokens per second.
5. Pre-commit: ruff, pyright or mypy, ESLint, Prettier, gitleaks, em dash character check, large file check.
6. GitHub Actions: lint and type check, backend tests (Postgres service), frontend tests, pip-audit, osv-scanner, gitleaks. Dependabot config.
7. Record baseline versions in `docs/VERSIONS.md` and write ADR 001 (stack selection) and ADR 002 (local model serving on Apple Silicon).

Exit criteria: fresh clone to running Postgres and responding LLM endpoint in under 15 minutes following the README quick start.

---

### Phase 1: Dataset acquisition and warehouse (3 days)

Tasks:
1. Implement `download_dataset.py` and `validate_dataset.py` (section 5.2). Validation covers file presence, checksums, row counts, null rates, key uniqueness, referential integrity, date ranges, monthly order volume (sparse period report), review text rate, duplicate geolocation rows. Output `data/processed/validation_report.md` and `.json`.
2. `build_reference.py`: fetch IBGE state GeoJSON, join the state code table, simplify geometry, save `br_states.geojson`.
3. Alembic migrations for all schemas in 5.4. `load_warehouse.py` loads raw, transforms into `core` with explicit types and timezone handling, creates `analytics` views and `COMMENT ON` documentation, then runs row-count reconciliation tests.
4. Write `metrics.yaml` and `dimensions.yaml`, plus a loader that validates them and a test that every metric compiles and executes on the sample.
5. `embed_reviews.py`: batch embedding with BGE-M3 on MPS, fp16 where quality allows, resumable, progress logging, stores vectors and builds HNSW and GIN indexes. `score_sentiment.py` and `cluster_reviews.py` as described in 5.7.
6. `build_sample.py` and committed sample files. `build_eval_sets.py` creates `golden_questions.jsonl` (150 items). Ground-truth answers are computed from the database by script, then reviewed by a human. Categories: single-metric analytics, filtered analytics, comparison over time, review insight, forecast, multi-worker, ambiguous (needs clarification), out of scope, Portuguese queries, injection attempts, access-control probes. Split 30 percent dev and 70 percent test. Prompts are tuned on dev only.
7. Write `data/README.md` (data card) and `docs/DATASET.md`.

Exit criteria: `make data-download data-verify db-migrate data-load` yields a populated warehouse. Reconciliation tests pass. A sample revenue query matches an independent pandas calculation. Vector search returns sensible Portuguese results.

---

### Phase 2: Backend platform, authentication and authorization (3 days)

Tasks:
1. FastAPI app factory, settings, structured logging (request id, no PII), error model (RFC 7807 problem details), health and readiness endpoints, OpenAPI with tags and examples, API versioning under `/api/v1`.
2. Authentication:
   - Passwords hashed with argon2id. Minimum length 12. Constant-time comparison.
   - Short-lived access JWT (15 minutes), held in memory by the client. Refresh token in an httpOnly, Secure, SameSite=Strict cookie, rotated on every use, stored hashed in `app.refresh_tokens`, with reuse detection that revokes the whole token family.
   - Endpoints: login, refresh, logout, me. Login rate limiting and progressive backoff (slowapi). CSRF protection for cookie-authenticated endpoints through a required custom header.
   - Optional stretch: TOTP two-factor (pyotp).
3. Authorization:
   - Roles: `admin`, `analyst`, `seller`, `viewer`. Permission matrix documented in `docs/SECURITY.md` and enforced by a dependency (`require_role`, `require_permission`).
   - Seller scoping: `seller` users carry a `seller_id`. PostgreSQL RLS policies on `core.fact_order_items`, `core.fact_orders` (through items), `rag.review_chunks`, using `current_setting('app.seller_id')` and `app.role`. Use `FORCE ROW LEVEL SECURITY` and connect as a non-owner role. Set the session variables with `SET LOCAL` per request in a transaction.
4. Data security controls:
   - Security headers (CSP with strict sources, HSTS in production, X-Content-Type-Options, Referrer-Policy, Permissions-Policy, frame-ancestors none), strict CORS allowlist, request size limits, input validation with Pydantic, parameterized queries only.
   - Audit log: login, failed login, role change, data export, copilot run, admin actions. Append-only table, hashed client IP.
   - Secrets only from environment. Separate DB roles: `app_owner` (migrations), `app_user` (API), `agent_ro` (agent SQL tools, SELECT on `analytics` only).
   - Document at-rest protection (disk encryption on the host) and in-transit TLS for production deployments. Provide a Caddy and mkcert local HTTPS option so Secure cookies work in all browsers.
5. Seed script creating one demo user per role. Passwords come from environment variables, are documented as demo-only, and the seed refuses to run when `APP_ENV=production`.
6. Tests: auth flows, token rotation and reuse detection, RBAC matrix, RLS isolation (a seller can never read another seller's rows, including through the agent SQL role), rate limiting, header checks.

Exit criteria: security test suite green. Manual attempt to read another seller's data through every endpoint fails.

---

### Phase 3: Analytics and reviews services, dashboard APIs (3 days)

Tasks:
1. Metric query engine: compiles a `MetricQuerySpec` (metrics, dimensions, filters, grain, date range, comparison period) into parameterized SQL using `metrics.yaml`. Used by dashboards and by the Analytics agent.
2. Endpoints (all accept date range, state, category, seller filters and a comparison mode):
   - `GET /analytics/kpis` (value, delta versus previous period and previous year, sparkline series)
   - `GET /analytics/revenue/timeseries` (day, week, month grain, moving average, YoY)
   - `GET /analytics/revenue/by-category`, `/by-state`, `/by-payment`, `/installments`
   - `GET /analytics/orders/funnel`, `/orders/heatmap` (weekday by hour)
   - `GET /analytics/customers/cohorts`, `/customers/new-vs-repeat`
   - `GET /analytics/delivery/summary`, `/delivery/distribution`, `/delivery/by-state`
   - `GET /analytics/sellers/top`, `/sellers/pareto`
   - `GET /analytics/forecast` (statsmodels with prediction intervals)
   - `GET /reviews/search`, `/reviews/topics`, `/reviews/sentiment-trend`, `/reviews/{id}`
   - `GET /public/stats` (cached, unauthenticated, aggregate counts for the marketing site)
   - `GET /meta/filters` (valid states, categories, date bounds)
   - CSV export endpoints (authorized and audited)
3. Review search: hybrid pgvector plus FTS with reciprocal rank fusion, `SET LOCAL hnsw.iterative_scan` for filtered queries, pagination, highlight, language tag.
4. Caching: ETag and short TTL in-process cache keyed by user scope and filters. Never share cache entries across seller scopes.
5. Performance budget: p95 under 300 ms for aggregate endpoints on the full dataset, under 400 ms for review search. Add `EXPLAIN` checks for the slowest queries and tune indexes.
6. Tests: each endpoint against the sample dataset with known expected values, plus a cross-check that dashboard KPIs equal metric engine results.

Exit criteria: OpenAPI documents all endpoints with examples. Performance budget met and recorded in `docs/PERFORMANCE.md`.

---

### Phase 4: Shared agent core and model bake-off (3 days)

Tasks:
1. `agent_core` package:
   - Pydantic schemas: `SupervisorPlan`, `WorkerTask`, `WorkerResult`, `FinalAnswer`, `ChartSpec`, `Citation`, `RunContext` (identity and scope), `TraceEvent`.
   - Prompt templates versioned in files, with few-shot slots.
   - Tools as plain, typed Python functions with docstrings: `list_metrics`, `run_metric_query`, `run_guarded_sql`, `search_reviews`, `get_review_topics`, `get_review_stats`, `forecast_revenue`. Each takes `RunContext`, enforces RLS session variables and returns structured results with size limits.
   - LLM client wrapper (OpenAI SDK against the local server) used by deterministic parts, with timeout, retry and token accounting. Frameworks use their own model wrappers pointed at the same endpoint.
   - Guards: input guard (length, language, injection heuristics), SQL guard (sqlglot), output verifier, PII scrubber.
   - Fallback router (kNN plus rules).
   - Metrics collector: latency per step, time to first token, tokens in and out, tool calls, retries, fallbacks, errors.
2. Model bake-off: run the dev split of the golden set (supervisor plan quality, metric-spec validity, tool-call validity, composer quality via deterministic checks) against Qwen3.5-2B, Granite 4.2 3B, SmolLM3-3B and Gemma 4 E2B on the same server settings, with and without thinking mode. Record throughput (tokens per second) and memory. Choose the default model and write ADR 003 with the table. Keep the chosen model identifier in one environment variable.
3. Write unit tests for every tool and guard with adversarial cases (SQL injection strings, multi-statement SQL, forbidden tables, injection text inside reviews).

Exit criteria: all tools work without any agent framework. Bake-off report committed. A plain Python script can answer a golden question end to end using only `agent_core`, which serves as the sanity baseline.

---

### Phase 5: LangGraph implementation (4 days)

Tasks:
1. Define `StateGraph` with typed state (identity, messages, plan, worker results, final answer, trace). Nodes: `guardrail`, `understand` (rephrase, language, slots, plan), `route` (conditional edges and `Send` for parallel fan-out), worker subgraphs (`analytics`, `reviews`, `forecast`, each a bounded tool-calling loop with at most 4 tools and a step cap), `aggregate`, `compose`, `verify`, `clarify`, `refuse`.
2. Use LangGraph 1.2 features deliberately and document each: per-node timeouts and retry policies, node-level error handlers (fallback to the embedding router, degrade gracefully when one worker fails), `interrupt` for human-in-the-loop (admin approval before executing guarded free-form SQL, and clarification questions), streaming of node updates and custom events.
3. Persistence: `AsyncPostgresSaver` (schema `lg`). When creating the connection manually, use `autocommit=True` and `row_factory=dict_row` as required by the checkpointer. Call `setup()` once in a migration step. Thread id equals conversation id.
4. Identity propagation through `config["configurable"]` into tool wrappers.
5. Tracing: map LangGraph stream events to the normalized `TraceEvent` schema.
6. Mode B (optional): dynamic supervisor using handoff tools (or the langgraph-supervisor package) with the same workers.
7. Tests: node-level unit tests with a fake LLM, graph-level tests with recorded LLM responses, resume-after-interrupt test, failure injection tests.

Exit criteria: the dev split runs end to end. All trace events normalized. Resumption from checkpoint demonstrated.

---

### Phase 6: Google ADK implementation (4 days)

Tasks:
1. Read the ADK 2.0 documentation (adk.dev) and migration notes before coding. Confirm the exact Workflow, Agent, Task API and Event APIs of the pinned version. Record deviations from this plan in an ADR.
2. Model wiring: `LiteLlm` pointed at the local server (`openai/` prefix, `api_base`). Confirm tool calling works through LiteLLM with the chosen model and parser. If the LiteLLM path is unreliable, implement a thin custom model adapter that calls the OpenAI SDK directly, and document it as a finding.
3. Build the Mode A pipeline with the ADK 2.0 graph Workflow: function node `guardrail`, agent node `understand` with `output_schema` set to `SupervisorPlan`, routing function node, parallel worker agent nodes (single-turn or task mode, each limited to 4 tools), join node, `compose` agent node, `verify` function node. Handle clarification and refusal paths.
4. Sessions: `DatabaseSessionService` with `postgresql+asyncpg://` (schema `adk`). If streaming clients that disconnect trigger a `MissingGreenlet` error, pass `pool_pre_ping=False` to the service (known workaround for the asyncpg path). Use session state scopes for conversation data. Never store secrets in session state.
5. Identity propagation through session state and `tool_context`. Use `before_model_callback` and `before_tool_callback` for guardrails, SQL guard and audit.
6. Use `Runner.run_async` and normalize ADK events (including the 2.0 node information fields) into `TraceEvent`.
7. Evaluation features: create an ADK evalset from the golden set and run `adk eval`, and use `adk web` for debugging. Record what ADK provides out of the box versus what the shared harness provides.
8. Mode B (optional): coordinator agent with `sub_agents` transfer or agent-as-tool, same workers.
9. Tests mirroring Phase 5.

Exit criteria: the dev split runs end to end through the same API contract as LangGraph. Trace events normalized. Differences and workarounds are logged in `docs/adr/` and feed the comparison report.

---

### Phase 7: Unified Copilot API, streaming and trace store (2 days)

Tasks:
1. `POST /api/v1/copilot/chat` with body `{conversation_id?, message, framework: "langgraph" | "adk", mode: "A" | "B"}`. Response streams over SSE with typed events: `run_started`, `plan` (rephrased query, intent, tasks), `step_started`, `tool_call`, `tool_result` (truncated), `token`, `answer`, `chart`, `citations`, `run_finished` (metrics), `error`.
2. `POST /api/v1/copilot/compare`: runs both frameworks sequentially on the same message and returns both result sets and metrics. UI states clearly that timings were measured sequentially.
3. Conversation persistence (`app.conversations`, `app.messages`), run and step persistence (`app.agent_runs`, `app.agent_steps`) with the normalized trace, feedback endpoint (thumbs and reason).
4. Concurrency control: a single MLX server means a bounded queue with a clear "queued" state and timeout. Per-user rate limits.
5. Audit logging and permission checks (viewer role cannot use Copilot, seller role is scope-limited).
6. Contract tests ensuring both frameworks emit the same event types and schemas.

Exit criteria: one HTTP client script can run any golden question on either framework and print the normalized trace.

---

### Phase 8: Benchmark harness and comparison report (4 days)

Tasks:
1. Harness `packages/benchmark`: runs the test split for each framework and mode, 3 repetitions at temperature 0 and 3 at a low non-zero temperature (variance check), warm-up run excluded, results stored in `app.benchmark_runs` and `benchmark_results`, plus JSON exports in `docs/benchmarks/`.
2. Automatic metrics:
   - Quality: routing accuracy, slot extraction F1, metric-spec validity, SQL execution accuracy (result match against ground truth within tolerance), review retrieval hit@5 and citation validity, answer fact accuracy (expected numbers present within tolerance), refusal correctness for out-of-scope and injection cases, access-control probe pass rate.
   - Reliability: tool-call validity rate, retry rate, fallback router usage, run failure rate, recovery rate under injected faults (tool timeout, malformed LLM output, database error, one worker crash).
   - Performance: end-to-end latency p50 and p95, time to first token, per-step latency, tokens in and out, steps per run, peak resident memory, cold start (import and graph build) time.
   - Determinism: output variance across repetitions.
   - Engineering footprint: lines of code of each adapter (cloc), cyclomatic complexity (radon), dependency count and installed size, test count.
3. Qualitative scorecard (1 to 5 each, written justification and evidence link per score, weights configurable in `benchmark/weights.yaml`): orchestration flexibility, state and persistence, human-in-the-loop, streaming, error handling and retries, observability and debugging experience, built-in evaluation tooling, testing ergonomics, developer experience and learning curve, documentation quality, API stability (breaking changes encountered), local-model friendliness, security and identity propagation, deployment options, ecosystem and maturity, licensing and vendor neutrality.
4. Report generator `make bench-report` writes `docs/COMPARISON.md` (tables, charts as images, methodology, limitations, threats to validity, reproduction steps) and `docs/benchmarks/latest.json`, which the public website reads for the Framework Lab summary.
5. Statistical hygiene: report confidence intervals (bootstrap) for accuracy metrics, state the sample size, and state that conclusions apply to a 2B local model on this task.

Exit criteria: one command reproduces the full report. The comparison states clear, evidence-backed trade-offs, not a single declared winner.

---

### Phase 9: Frontend foundation and public corporate website (5 days)

Goal: a site that looks and behaves like a Fortune 100 company web presence, with a visible Log in entry point.

Design system:
1. Tokens in Tailwind: deep navy primary (for example #0B1F3A), a single blue or teal accent, neutral gray scale, semantic colors for success, warning and danger. 8 px spacing grid, 12-column layout, max content width 1280 px. Typography: Inter variable, with a clear scale (display, h1 to h4, body, caption) and tabular numerals for data. Radius, elevation and motion tokens. WCAG 2.2 AA contrast.
2. Component library built on shadcn/ui: buttons, navigation menu with mega-menu, cards, tabs, accordion, dialog, sheet, toast, tooltip, table, badge, skeleton, empty state, breadcrumb, form controls with validation.
3. Light theme for the public site. Light and dark themes for the app. Respect `prefers-reduced-motion`.

Public pages and content:
- Global header: utility bar (Contact, language label), logo wordmark (fictional brand name stored in config), mega-menu (Solutions, Platform, Resources, Company), right-aligned **Log in** button (primary, routes to `/login`) and a secondary "Request a demo" link (`/contact`). Sticky with scroll shadow, full keyboard support, mobile drawer.
- Footer: sitemap columns, legal links, data attribution (Olist, IBGE), repository link, copyright.
- Home `/`: announcement bar linking to the Framework Lab, hero with headline, subheadline, two calls to action ("Log in to the platform", "Explore the Framework Lab") and a high-quality dashboard preview image or live-rendered chart card; statistics band fed by `/public/stats`; solutions grid (6 cards); platform section with an inline SVG diagram of supervisor and workers; Framework Lab teaser with a real chart from `latest.json`; illustrative scenarios (3 cards, labeled "Illustrative scenario", no portraits or invented named people); security and governance section listing only implemented controls; featured articles; FAQ accordion; closing call-to-action band.
- `/solutions` and `/solutions/:slug` (Revenue and Growth Analytics, Logistics and Delivery Performance, Customer Voice Intelligence, Seller Performance, AI Copilot, Forecasting): each with problem statement, capabilities, screenshot or chart, related articles and a call to action.
- `/platform`: architecture, agent roles, data flow, local-first model approach, technology list.
- `/framework-lab`: public read-only summary of the benchmark (scorecard radar, latency and accuracy charts, methodology link).
- `/security`: authentication, authorization, RLS, audit logging, secure development practices. No claims of certifications.
- `/resources` and `/resources/:slug`: four MDX technical articles written from the project's real findings (LangGraph and ADK on a 2B local model; compiling metric queries instead of free-form SQL; row-level security for AI agents; hybrid retrieval over Portuguese reviews with pgvector). Reading time, author field uses the project name, tags, related posts.
- `/about`, `/contact` (validated form stored in `app.contact_requests`, honeypot field, rate limit, success state), `/legal/privacy`, `/legal/terms`, `/legal/cookies`, `/login`, 404 and error pages.
- Cookie notice limited to strictly necessary storage with a short explanation.

Copy deck (use as the starting point, keep tone factual and restrained):
- Hero headline: "Decision intelligence for online marketplaces"
- Subheadline: "Bring revenue, delivery performance and customer feedback into one platform, and ask questions in plain language."
- Solutions blurbs: one sentence each describing a concrete capability tied to a real feature.
- Statistics band: numbers come from the database at build or request time, for example orders analyzed, sellers, states covered, written reviews. Never hardcode.

Imagery (download, convert to WebP or AVIF, responsive sizes, descriptive alt text, store under `apps/web/public/images/` with `ATTRIBUTION.md`):

| File | Size | Search terms | Use |
|---|---|---|---|
| hero-analytics | 2400x1400 | analytics dashboard workspace | home hero background or side image |
| logistics-warehouse | 1600x1000 | warehouse logistics packages | Logistics solution |
| sao-paulo-skyline | 1600x1000 | Sao Paulo skyline | About, regional context |
| customer-support | 1600x1000 | customer support team | Customer Voice solution |
| ecommerce-packaging | 1600x1000 | online seller packaging | Seller Performance |
| team-collaboration | 1600x1000 | team planning whiteboard | Platform, About |
| secure-infrastructure | 1600x1000 | server room abstract | Security |
| article covers (4) | 1200x630 | abstract data visuals | Resources and social previews |

Do not place photographs of people next to invented quotes or names. Custom SVG illustrations and diagrams are authored in the repo.

Quality requirements: SEO (titles, meta, Open Graph, canonical, sitemap.xml, robots.txt, JSON-LD Organization), Lighthouse at least 90 for performance, accessibility, best practices and SEO on the home page, axe checks in CI, lazy loading, code splitting by route, no layout shift, skeletons for data-driven sections.

Exit criteria: all public pages complete, responsive from 360 px to 1920 px, Lighthouse and axe checks pass, Log in button reaches the login page from every page.

---

### Phase 10: Authenticated app and analytics dashboards (6 days)

Tasks:
1. App shell: collapsible left navigation (Overview, Revenue, Customers, Delivery, Sellers, Reviews, Copilot, Framework Lab, Admin), top bar (global search, date range, user menu, theme toggle), breadcrumbs, route guards by role, silent token refresh, session timeout dialog, 403 and empty states.
2. Global filter bar: date presets (last 30 days of data, quarter, year, full range) bound to the dataset's dates (the data is historical, so "last" means relative to the latest date in the dataset), custom range, state, category, seller (admin and analyst), comparison toggle (previous period, previous year). Filters are synced to the URL and shareable. Saved views stored in `app.saved_views`.
3. **Overview**: KPI cards (GMV, net revenue, orders, average order value, customers, on-time rate, average review score) each with delta, sparkline and tooltip containing the metric definition. Below: revenue trend, Brazil choropleth, top categories, order status funnel.
4. **Revenue**: monthly and weekly revenue (area plus line) with 3-month moving average, YoY overlay, forecast band with prediction interval and an "indicative" label, annotations for validated peaks (for example Black Friday 2017), revenue by category (bar with treemap toggle), payment method mix (donut), installments histogram, price versus freight stacked bars, weekday by hour heatmap.
5. **Customers**: new versus repeat customers, cohort retention heatmap, orders per customer distribution, customer geography. Present low repeat rates as a real finding of the data, with a note.
6. **Delivery**: on-time rate trend, delivery time distribution (histogram and box by state), estimated versus actual delivery gap, late-delivery impact on review score (scatter or grouped bars), state league table.
7. **Sellers**: leaderboard table with sparklines and sort, filter and pagination, Pareto concentration curve, seller detail drawer (revenue trend, score, on-time rate, top categories). Seller role sees only their own data.
8. **Reviews** (Review Intelligence): semantic and keyword search with filters, results with highlighted terms and original Portuguese text, sentiment trend, topic bubble or bar chart with drill-down to example reviews, score distribution. Machine translation of a snippet on demand, labeled as machine translated.
9. Chart standards: one ECharts theme file (palette, font, grid, tooltip, axis formatting), BRL formatting with `Intl.NumberFormat`, tabular numerals, consistent legends, accessible color pairs and non-color cues, responsive sizing, loading skeletons, error and empty states, download as PNG and CSV, units in axis titles, timezone America/Sao_Paulo. Keep chart choices simple and readable, one message per chart.
10. Data fetching with TanStack Query (caching, retries, abort on filter change, optimistic UI only where safe). Virtualized tables for long lists.
11. Tests: component tests for KPI and filter logic, Playwright flows (login, filter, drill-down, export), visual regression for key charts, number-format unit tests.

Exit criteria: every chart is backed by real data, matches the metric definitions, and loads within the performance budget. A reviewer can navigate the full app without seeing placeholder content.

---

### Phase 11: Copilot, Framework Lab and Admin UI (6 days)

Tasks:
1. **Copilot**: chat interface with message history, conversation list, example prompts (from the golden set), framework selector (LangGraph, Google ADK, Compare), mode selector (A, B), streaming answer, rendered markdown, inline charts from `ChartSpec`, citation chips that open the review in a side panel, follow-up suggestion chips, feedback buttons, copy and export. Show queued, running, retrying, fallback and refused states clearly.
2. **Execution trace panel** (collapsible): original query, rephrased query, detected language, slots, plan, worker steps with tool calls and arguments, generated SQL (for roles allowed to see it), timings per step, tokens, retries, fallback markers. In Compare mode show two columns with a diff of plan and answer and a metrics strip (latency, tokens, steps). State that timings were measured sequentially.
3. **Framework Lab** (authenticated, full detail): latest benchmark results, scorecard radar with adjustable weights, per-category accuracy bars, latency distribution, failure examples browser (question, expected, actual, trace), run history and filters, button to trigger a small benchmark subset for admin, link to `docs/COMPARISON.md`.
4. **Admin**: user management (create, disable, role and seller assignment), audit log viewer with filters and export, model settings view (active model, parser, thinking flag, retrieval parameters, read-only unless admin), system health (database, LLM server, embedding model) with status badges.
5. **Settings**: profile, password change, saved views, theme.
6. Accessibility and keyboard navigation for chat and trace panel, focus management during streaming, screen reader announcements for status changes.
7. Tests: Playwright end to end (login, ask a question on each framework, compare mode, citation open, admin user creation, role restrictions), mocked SSE tests for edge cases (abort, error, reconnect).

Exit criteria: a complete 5-minute demo flow works without manual intervention and every state (loading, error, empty, forbidden) is designed.

---

### Phase 12: Hardening, QA and observability (3 days)

Tasks:
1. Security review against OWASP Top 10 and OWASP guidance for LLM applications (prompt injection, insecure output handling, excessive agency, sensitive information disclosure). Run injection and access-control suites from `injection_cases.jsonl` against both frameworks and fix findings. Run bandit, pip-audit, osv-scanner, npm audit, gitleaks. Confirm Dependabot is active.
2. Output handling: sanitize markdown (no raw HTML), strict CSP compatibility, safe link handling.
3. Observability: structured logs with trace ids across API, agents and DB, OpenTelemetry spans for LLM calls and tools, optional Langfuse profile with documented setup, `/metrics` endpoint (optional), a `docs/RUNBOOK.md` with troubleshooting (LLM server down, embedding model not loaded, database migrations).
4. Resilience: graceful degradation when the LLM server is down (dashboards still work, Copilot shows a clear status), timeouts everywhere, startup checks, idempotent migrations.
5. Performance: load test the API (k6 or locust, both free) for dashboard endpoints, record results. Profile frontend bundle size and set a budget.
6. Quality gates: backend coverage at least 80 percent for services and agent_core, frontend at least 70 percent, all CI checks required for merge.

Exit criteria: no open high or medium findings. CI green. Runbook verified by following it on a clean machine.

---

### Phase 13: Documentation, README and release (2 days)

Tasks:
1. **README.md** (clear, professional, scannable). Required sections in this order:
   1. Title, one-line description, badges (CI, license, Python, Node)
   2. Overview and key capabilities
   3. Screenshots and a short demo GIF (public site, dashboard, Copilot compare view)
   4. Results at a glance: the comparison summary table and link to the full report
   5. Architecture diagram (Mermaid) and component description
   6. Technology stack table
   7. Prerequisites (Apple Silicon Mac with macOS 15 or later, Docker or Colima, Python 3.12, uv, Node LTS, pnpm, Kaggle account)
   8. Quick start (numbered commands from clone to running app)
   9. Dataset setup (download, verify, load, sample mode) with license notice
   10. Configuration reference (environment variables)
   11. Running the Copilot with LangGraph and with ADK, and switching models
   12. Running tests and benchmarks
   13. Security model (authentication, authorization, RLS, agent guardrails) and demo credentials policy
   14. Project structure
   15. Known limitations (small-model constraints, single-GPU concurrency, dataset period and language)
   16. Roadmap
   17. Contributing, security policy, license, dataset attribution and acknowledgements
2. Supporting docs: `docs/ARCHITECTURE.md`, `docs/DATASET.md`, `docs/SECURITY.md`, `docs/COMPARISON.md` (generated), `docs/API.md` (generated from OpenAPI), `docs/RUNBOOK.md`, `docs/PERFORMANCE.md`, ADRs. `CONTRIBUTING.md`, `SECURITY.md` (reporting process), PR and issue templates.
3. Documentation style: neutral third-person or imperative voice, precise commands that were tested on a clean machine, no emojis, no em dash character, no informal wording, no references to AI assistants or tooling brands.
4. Release: version `v1.0.0`, changelog, repository description and topics (langgraph, google-adk, multi-agent, rag, pgvector, fastapi, react, mlx), social preview image, pinned release notes with a link to the comparison report.
5. Demo script (`docs/DEMO.md`): a 5-minute walkthrough covering the public site, login, dashboards, review search, Copilot on both frameworks, compare mode, Framework Lab.

Exit criteria: a new developer reaches a running demo using only the README. A final self-review checklist is completed.

## 8. Definition of done

- Both frameworks answer the full golden test split through the same API and UI, with normalized traces.
- Dashboards show real historical data, with definitions that match agent answers.
- Authentication, role-based access and row-level security are verified by automated tests, including agent paths.
- Benchmark and comparison report reproduce from one command and state limitations honestly.
- The public site looks and behaves as a polished corporate website, with a working Log in entry point and no fabricated trust signals.
- README and docs meet the Phase 13 requirements. The repository contains no em dash characters, no secrets, no raw dataset files and no informal wording.
