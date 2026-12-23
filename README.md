# Marketplace Intelligence Copilot

**A governed analytics platform for marketplace operations, with a natural language Copilot built twice (LangGraph and Google ADK) behind one API, and a reproducible benchmark that compares them.**

[![CI](https://github.com/gulkhan92/marketplace-copilot-langgraph-vs-adk/actions/workflows/ci.yml/badge.svg)](https://github.com/gulkhan92/marketplace-copilot-langgraph-vs-adk/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![Python 3.12](https://img.shields.io/badge/python-3.12-3776AB.svg)
![Node LTS](https://img.shields.io/badge/node-LTS-339933.svg)
![PostgreSQL 17](https://img.shields.io/badge/PostgreSQL-17%20%2B%20pgvector-4169E1.svg)

## Table of contents

1. [Overview](#overview)
2. [Objectives](#objectives)
3. [What we build](#what-we-build)
4. [How it helps](#how-it-helps)
5. [Architecture](#architecture)
6. [Technology stack](#technology-stack)
7. [Prerequisites](#prerequisites)
8. [Quick start](#quick-start)
9. [Dataset](#dataset)
10. [Configuration](#configuration)
11. [Running the Copilot](#running-the-copilot)
12. [Testing, benchmarks and quality gates](#testing-benchmarks-and-quality-gates)
13. [Security model](#security-model)
14. [Observability and operations](#observability-and-operations)
15. [Project structure](#project-structure)
16. [Documentation](#documentation)
17. [Known limitations](#known-limitations)
18. [Roadmap](#roadmap)
19. [Contributing, license and attribution](#contributing-license-and-attribution)

## Overview

Marketplace operations teams answer the same questions every week: how revenue is developing, where deliveries are late, which sellers drive growth and what customers complain about. The answers sit in a relational warehouse and in thousands of free text reviews, and reaching them usually means a request to an analyst.

This repository is a complete, locally runnable platform that closes that gap. It combines governed dashboards, review search and a multi-agent Copilot that answers questions in English or Portuguese. Every number the Copilot states is computed by a deterministic tool from a shared semantic layer and checked against the tool output before it is shown.

The Copilot is implemented twice, once with [LangGraph](https://langchain-ai.github.io/langgraph/) and once with [Google ADK](https://google.github.io/adk-docs/), on one shared core of guards, tools, prompts and verifier. Both sit behind the same API contract and produce the same normalized trace. This isolates the orchestration layer and makes the two frameworks directly comparable in the application and in a benchmark.

Everything runs on one Apple Silicon machine with free software and a small local language model. No paid API and no cloud inference is used.

The data is the public [Olist Brazilian E-Commerce dataset](https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce). All content is an illustrative scenario built on it.

## Objectives

| # | Objective | How it is met |
|---|---|---|
| 1 | Answer business questions in plain language, in English and Portuguese | Supervisor and specialist agents over a semantic metric layer, a review retrieval tool and a forecasting tool |
| 2 | Make every figure trustworthy | One definition per metric, deterministic tools, a verifier that accepts only numbers present in tool results, and traces for every step |
| 3 | Keep data private by design | Authentication, role based access, Row Level Security in the database, a read only agent role, and an input and SQL guard |
| 4 | Compare two orchestration frameworks fairly | One shared agent core, one API contract, a normalized trace, and a scripted benchmark with statistics and fault injection |
| 5 | Be operable | Structured logs with trace ids, metrics, optional trace export, graceful behaviour when the model server is down, a runbook |
| 6 | Be reproducible | Pinned tooling, migrations that are safe to rerun, a documented load test, coverage and bundle budgets enforced by the build |

## What we build

**Public website.** A corporate site with solution pages, a platform and security overview, articles, a contact form and a Log in entry point. It makes no third party requests and shows no unverifiable claims.

**Analytics workspace.** Signed in dashboards for revenue, customers, delivery, sellers and reviews, with filters, period comparison, saved views, CSV and image export, and a forecast. Review search combines full text and vector similarity.

**Copilot.** A chat interface that streams the plan, tool calls and answer. It cites reviews, draws charts, hides generated SQL from roles that do not need it, and can run both frameworks side by side on the same question.

**Framework Lab.** Stored benchmark runs, accuracy by category, latency, failure examples and a weighted scorecard. It reports what is missing and declares no winner.

**Administration.** User management, an append only audit log with export, and a system health view.

**Backend platform.** A FastAPI service with token authentication, Row Level Security, rate limits, response caching and typed streaming events.

**Benchmark harness.** A command line tool that runs the golden question set through both frameworks, scores the results with deterministic code, and generates the comparison report.

## How it helps

| Audience | Benefit |
|---|---|
| Operations and finance teams | Self service answers with the same definitions as the dashboards, in the language they write in |
| Sellers | A view of their own business only, enforced in the database, not in the interface |
| Analysts | A governed metric layer, an audit trail and visible reasoning for each answer |
| Engineers choosing an agent framework | A like for like comparison on one task, with footprint, reliability, latency and fault behaviour measured |
| Security and compliance reviewers | Documented controls, each backed by a test, and a reviewed list of open items |

## Architecture

The diagram shows the end to end flow: a person in the browser, the API with its security layers, the two interchangeable agent runtimes on a shared core, the data tier with its isolation controls, and the offline pipelines and benchmark that feed and evaluate the system.

```mermaid
%%{init: {"theme": "base", "flowchart": {"curve": "basis", "nodeSpacing": 40, "rankSpacing": 60}, "themeVariables": {"fontFamily": "Inter, Segoe UI, Arial, sans-serif", "fontSize": "15px", "lineColor": "#475569", "primaryTextColor": "#0f172a"}}}%%
flowchart TB

  USER(["<b>Business user</b><br/>admin, analyst, seller, viewer"])

  subgraph CLIENT["<b>1. CLIENT</b> &nbsp;|&nbsp; React 19, TypeScript, Vite"]
    direction LR
    WEB["<b>Public site</b><br/><i>marketing, login</i>"]
    APP["<b>Workspace</b><br/><i>dashboards, review search</i>"]
    CHAT["<b>Copilot UI</b><br/><i>SSE stream, charts, trace</i>"]
    LAB["<b>Framework Lab</b><br/><i>benchmark, scorecard</i>"]
  end

  subgraph EDGE["<b>2. API LAYER</b> &nbsp;|&nbsp; FastAPI, async"]
    direction LR
    SEC["<b>Security middleware</b><br/><i>CSP, CORS, rate limits,<br/>body limit, trace id</i>"]
    AUTH["<b>Auth and RBAC</b><br/><i>argon2id, JWT, refresh<br/>rotation, audit log</i>"]
    ROUTES["<b>Endpoints</b><br/><i>analytics, reviews, exports,<br/>admin, lab, copilot</i>"]
    GATE["<b>Run gate</b><br/><i>queue, timeouts,<br/>model status</i>"]
  end

  subgraph AGENTS["<b>3. AGENT LAYER</b> &nbsp;|&nbsp; one API contract, two runtimes"]
    direction TB
    subgraph RUNTIMES["<b>Interchangeable orchestration</b>"]
      direction LR
      LG["<b>LangGraph</b><br/><i>state graph, checkpointer</i>"]
      ADK["<b>Google ADK</b><br/><i>agents, session service</i>"]
    end
    subgraph CORE["<b>Shared agent core</b> &nbsp;|&nbsp; <i>agent_core</i>"]
      direction LR
      IG["<b>Input guard</b><br/><i>injection, PII</i>"]
      SUP["<b>Supervisor</b><br/><i>route, plan, clarify</i>"]
      WK["<b>Workers</b><br/><i>analytics, reviews, forecast</i>"]
      VER["<b>Verifier</b><br/><i>numbers match tool output</i>"]
    end
    LLM["<b>Local LLM</b><br/><i>MLX, OpenAI compatible</i>"]
  end

  subgraph TOOLS["<b>4. GOVERNED TOOLS</b>"]
    direction LR
    SEM["<b>Semantic layer</b><br/><i>metrics.yaml, dimensions.yaml</i>"]
    SQLG["<b>SQL guard</b><br/><i>sqlglot allowlist,<br/>forced LIMIT</i>"]
    RET["<b>Review search</b><br/><i>full text + vectors,<br/>rank fusion</i>"]
    FC["<b>Forecast</b><br/><i>Holt-Winters</i>"]
  end

  subgraph DATA["<b>5. DATA TIER</b> &nbsp;|&nbsp; PostgreSQL 17 + pgvector"]
    direction LR
    WH[("<b>Warehouse</b><br/><i>raw, core, analytics</i>")]
    RAG[("<b>Review index</b><br/><i>chunks, HNSW vectors,<br/>sentiment, topics</i>")]
    APPDB[("<b>App schema</b><br/><i>users, audit, runs,<br/>checkpoints</i>")]
    RLS{{"<b>Row Level Security</b><br/><i>app_user, app_full,<br/>agent_ro, agent_reviews</i>"}}
  end

  subgraph OFFLINE["<b>6. OFFLINE PIPELINES AND EVALUATION</b>"]
    direction LR
    ETL["<b>Dataset load</b><br/><i>Olist CSV, validation</i>"]
    NLP["<b>NLP jobs</b><br/><i>bge-m3 embeddings,<br/>sentiment, topics</i>"]
    BENCH["<b>Benchmark harness</b><br/><i>golden set, faults,<br/>bootstrap statistics</i>"]
    REP["<b>Comparison report</b><br/><i>generated, no winner</i>"]
  end

  subgraph OPS["<b>7. OBSERVABILITY</b>"]
    direction LR
    LOGS["<b>Structured logs</b><br/><i>trace_id everywhere</i>"]
    MET["<b>Metrics</b><br/><i>/metrics, Prometheus</i>"]
    TRC["<b>Spans</b><br/><i>OpenTelemetry, Langfuse</i>"]
  end

  USER --> CLIENT
  CLIENT -- "<b>HTTPS</b><br/>JSON + SSE" --> SEC
  SEC --> AUTH --> ROUTES
  ROUTES --> GATE
  GATE -- "<b>identity from DB</b>" --> RUNTIMES
  LG --- CORE
  ADK --- CORE
  IG --> SUP --> WK --> VER
  SUP <-. "<b>chat + tools</b>" .-> LLM
  WK --> TOOLS
  SEM --> SQLG
  ROUTES -- "<b>scoped queries</b>" --> RLS
  TOOLS -- "<b>read only roles</b>" --> RLS
  RLS --> WH
  RLS --> RAG
  RLS --> APPDB
  ETL --> WH
  NLP --> RAG
  WH --> NLP
  BENCH -- "<b>same questions</b>" --> RUNTIMES
  BENCH --> REP
  REP -.-> LAB
  EDGE -.-> OPS
  AGENTS -.-> OPS

  classDef client fill:#E0F2FE,stroke:#0369A1,stroke-width:2px,color:#0C4A6E
  classDef api fill:#EDE9FE,stroke:#6D28D9,stroke-width:2px,color:#3B0764
  classDef agent fill:#FEF3C7,stroke:#B45309,stroke-width:2px,color:#78350F
  classDef core fill:#FFEDD5,stroke:#C2410C,stroke-width:2px,color:#7C2D12
  classDef tool fill:#DCFCE7,stroke:#15803D,stroke-width:2px,color:#14532D
  classDef data fill:#DBEAFE,stroke:#1D4ED8,stroke-width:2px,color:#1E3A8A
  classDef guard fill:#FEE2E2,stroke:#B91C1C,stroke-width:2px,color:#7F1D1D
  classDef off fill:#F1F5F9,stroke:#475569,stroke-width:2px,color:#0F172A
  classDef ops fill:#FCE7F3,stroke:#BE185D,stroke-width:2px,color:#831843
  classDef user fill:#0F172A,stroke:#0F172A,color:#FFFFFF

  class USER user
  class WEB,APP,CHAT,LAB client
  class SEC,AUTH,ROUTES,GATE api
  class LG,ADK,LLM agent
  class IG,SUP,WK,VER core
  class SEM,SQLG,RET,FC tool
  class WH,RAG,APPDB data
  class RLS guard
  class ETL,NLP,BENCH,REP off
  class LOGS,MET,TRC ops

  style CLIENT fill:#F0F9FF,stroke:#0369A1,stroke-width:2px
  style EDGE fill:#F5F3FF,stroke:#6D28D9,stroke-width:2px
  style AGENTS fill:#FFFBEB,stroke:#B45309,stroke-width:2px
  style RUNTIMES fill:#FEF3C7,stroke:#B45309,stroke-dasharray:4 3
  style CORE fill:#FFF7ED,stroke:#C2410C,stroke-dasharray:4 3
  style TOOLS fill:#F0FDF4,stroke:#15803D,stroke-width:2px
  style DATA fill:#EFF6FF,stroke:#1D4ED8,stroke-width:2px
  style OFFLINE fill:#F8FAFC,stroke:#475569,stroke-width:2px
  style OPS fill:#FDF2F8,stroke:#BE185D,stroke-width:2px
```

### Components

| Layer | Component | Responsibility |
|---|---|---|
| Client | React single page application | Public site, workspace, Copilot with streamed events, Framework Lab, administration. The access token lives in memory only. |
| API | FastAPI service | Authentication, authorization, analytics and review endpoints, exports, typed event streaming, problem details for every error. |
| API | Run gate | A bounded queue for the single model server, per user rate limits, run timeouts, and an admission check that answers clearly when the model server is down. |
| Agents | Supervisor and workers | The supervisor routes, plans or asks for clarification. Analytics, reviews and forecast workers call typed tools. |
| Agents | LangGraph and Google ADK | Two orchestration implementations of the same behaviour, selected per request. |
| Agents | Verifier | Accepts only numbers present in tool results and marks forecasts and low confidence answers as indicative. |
| Tools | Semantic layer and SQL guard | Metrics are compiled from one definition file. Free form SQL is a fallback that is parsed, allowlisted and limited. |
| Data | PostgreSQL with pgvector | Warehouse, review chunks with HNSW vectors, application data. Sellers are isolated by Row Level Security. |
| Offline | Loaders, NLP jobs, benchmark | Dataset validation and load, embeddings, sentiment and topics, golden set scoring and report generation. |

### One question, end to end

1. The browser sends the question over HTTPS and opens an event stream.
2. Middleware assigns a trace id, applies limits and authenticates the caller. Role and seller scope are read from the database.
3. The run gate checks the model server and the queue, then starts the chosen runtime.
4. The input guard screens the text. The supervisor plans one to three worker tasks.
5. Workers call tools. Metric queries compile from the semantic layer and run as a read only role with the caller's scope applied below the model.
6. The composer writes the answer, the verifier checks every number against tool output, and the stream ends with the answer, charts and citations.
7. The run, its normalized trace and an audit entry are stored. The same trace id is in the logs, the spans and the database session name.

## Technology stack

| Area | Technology |
|---|---|
| Language and tooling | Python 3.12, uv, ruff, pytest |
| API | FastAPI, Pydantic v2, SQLAlchemy 2 (async), Alembic, structlog |
| Database | PostgreSQL 17, pgvector 0.8, Row Level Security |
| Orchestration | LangGraph and Google ADK 2.x |
| Language model | Qwen3.5-2B, 4-bit MLX build, served through an OpenAI compatible local server. Switchable by `LLM_MODEL`. |
| Retrieval | BAAI/bge-m3 embeddings, PostgreSQL full text search, reciprocal rank fusion |
| Forecasting | statsmodels (Holt-Winters) |
| SQL safety | sqlglot |
| Frontend | React 19, TypeScript, Vite, TanStack Query, Tailwind CSS v4, Radix UI, Apache ECharts |
| Frontend tests | Vitest, Testing Library, Playwright, axe-core |
| Security tooling | gitleaks, pip-audit, osv-scanner, bandit, npm audit, Dependabot |
| Observability | structlog, Prometheus text metrics, OpenTelemetry, optional Langfuse |
| Load testing | Locust |
| CI | GitHub Actions |

## Prerequisites

* Apple Silicon Mac with macOS 15 or later (the local model uses the Apple GPU through MLX)
* Python 3.12 and [uv](https://docs.astral.sh/uv/)
* Node.js LTS and npm
* PostgreSQL 17 with pgvector, through Docker (or Colima) or a native installation
* A Kaggle account, to download the dataset
* About 16 GB of memory is recommended with the model server and the database running together

## Quick start

```bash
# 1. Clone and configure
git clone https://github.com/gulkhan92/marketplace-copilot-langgraph-vs-adk.git
cd marketplace-copilot-langgraph-vs-adk
make setup                 # creates .env with random local secrets, installs Python packages

# 2. Database
make db-up                 # Docker, or: make db-native
make db-migrate            # schema, roles, policies, checkpoint tables

# 3. Data (see Dataset below)
make data-download && make data-load
make data-nlp              # embeddings, sentiment, topics
make db-seed               # demo users, passwords from .env

# 4. Services
make llm-up                # local model server (separate terminal)
make api                   # API on http://127.0.0.1:8080
make web-install && make web-dev    # web app on http://localhost:5173
```

Sign in with a demo account from the seed (`admin@example.com`, `analyst@example.com`, `seller@example.com`, `viewer@example.com`). The passwords are generated into your local `.env` and are never committed.

To try the interface without a model server, run `make api-stand-in`. It uses a scripted model, labels every run as such, and exercises the real adapters, tools and database. It is for demonstration and browser tests, not for measurement.

## Dataset

The Olist Brazilian E-Commerce Public Dataset covers about 100,000 orders from 2016 to 2018, with items, payments, delivery timestamps, sellers, products, customers and Portuguese review text.

```bash
make data-download         # needs Kaggle credentials (docs/DATASET.md)
make data-verify           # checksums
make data-validate         # writes data/processed/validation_report.md
make data-load             # loads the warehouse
make data-sample           # optional: 3 percent stratified sample for quick demos
```

Raw files are never committed. The dataset is licensed CC BY-NC-SA 4.0 (non-commercial), see [data/LICENSE-DATA.md](data/LICENSE-DATA.md). Details, the schema and the known data quirks are in [docs/DATASET.md](docs/DATASET.md).

## Configuration

All settings are environment variables documented in [.env.example](.env.example). The main groups:

| Group | Examples |
|---|---|
| Database | `POSTGRES_HOST`, `POSTGRES_PORT`, `POSTGRES_DB`, role passwords |
| API and security | `API_PORT`, `CORS_ORIGINS`, `JWT_SECRET`, `AUDIT_HASH_KEY`, `COOKIE_SECURE`, `LOGIN_RATE_LIMIT` |
| Model | `LLM_BASE_URL`, `LLM_MODEL`, `LLM_TIMEOUT_SECONDS`, `EMBEDDING_MODEL` |
| Copilot limits | `COPILOT_MAX_CONCURRENT`, `COPILOT_QUEUE_SIZE`, `COPILOT_RUN_TIMEOUT_SECONDS`, `COPILOT_RATE_PER_MINUTE` |
| Timeouts | `DB_STATEMENT_TIMEOUT_MS`, `DB_POOL_TIMEOUT_SECONDS`, `DB_CONNECT_TIMEOUT_SECONDS` |
| Observability | `LOG_LEVEL`, `METRICS_ENABLED`, `METRICS_TOKEN`, `OTEL_EXPORTER_OTLP_ENDPOINT` |

Production refuses to start with a missing secret, insecure cookies, an unprotected metrics endpoint, or an unreachable or unmigrated database.

## Running the Copilot

Choose the framework in the interface (LangGraph, Google ADK or Compare), or through the API:

```bash
export COPILOT_PASSWORD=...   # the analyst demo password
make copilot-client EMAIL=analyst@example.com FW=adk Q="What was GMV in 2017?"
make copilot-client EMAIL=analyst@example.com COMPARE=1 Q="Which category grew fastest in 2018?"
```

Two modes exist: **A**, a supervisor with specialist workers, and **B**, dynamic tool selection. To switch the model, set `LLM_MODEL` and restart `make llm-up`; both frameworks use the same endpoint. To compare candidate models, use `make bakeoff` ([docs/BAKEOFF.md](docs/BAKEOFF.md)).

When the model server is down, dashboards, reviews and exports keep working. The Copilot page shows the state and the API answers `503 llm-unavailable` ([docs/RUNBOOK.md](docs/RUNBOOK.md)).

## Testing, benchmarks and quality gates

```bash
make test-db               # backend tests on the test database
make coverage              # backend coverage gate (80 percent, services and agent core)
make web-test              # frontend unit tests
make web-coverage          # frontend coverage gate (70 percent)
make web-e2e               # browser tests, including accessibility and CSP checks
make web-budget            # bundle size budget
make security-scan         # bandit, pip-audit, npm audit, gitleaks
make load-test             # Locust against a running API
make bench                 # benchmark both frameworks (needs the model server and the golden set)
make bench-report          # regenerate docs/COMPARISON.md
```

Measured on the development machine (2026-12-23): 734 backend tests at 89.7 percent coverage of the gated packages, 234 frontend unit tests at 75.8 percent statement coverage, 178 browser tests, and a load test with no failed requests and a p95 under 200 ms at 50 concurrent users without the response cache. Details: [docs/PERFORMANCE.md](docs/PERFORMANCE.md).

### Results at a glance

The framework comparison is generated by `make bench-report` into [docs/COMPARISON.md](docs/COMPARISON.md). It already contains the engineering footprint, which is computed from the repository:

| Metric | LangGraph | Google ADK |
|---|---|---|
| Adapter lines of code | 1,149 | 1,630 |
| Direct dependencies | 4 | 5 |
| Distributions added beyond the shared core | 25 | 78 |
| Installed size of those (MB) | 33.2 | 332.2 |

Quality, latency, reliability and fault results need a model server and the golden question set, and have **not been recorded yet**. The report says so, and declares no winner.

## Security model

* **Authentication:** argon2id passwords, 15 minute access tokens kept in memory, refresh tokens in httpOnly cookies with rotation and reuse detection, login throttling with backoff.
* **Authorization:** four roles with explicit permissions checked on every endpoint. Role and scope are read from the database on every request.
* **Isolation:** PostgreSQL Row Level Security restricts sellers to their own rows. Agents run as read only roles, and the scope is applied below the model.
* **Agent guardrails:** an input guard (English and Portuguese, obfuscation aware), review text treated as untrusted data, a parsed and allowlisted SQL fallback, a verifier for numbers, rate limits, queues and timeouts.
* **Output handling:** answers render as text, links are restricted, generated SQL is hidden from roles that do not need it.
* **Browser policy:** the web build runs under a strict Content Security Policy with no inline scripts.
* **Verification:** an adversarial suite runs all 35 injection and access cases through both frameworks with a model that obeys every attack. A security review against the OWASP Top 10 and the OWASP Top 10 for LLM applications is in [docs/SECURITY.md](docs/SECURITY.md).

**Demo credentials policy.** Demo accounts are created by the seed script. Their passwords come from your local `.env`, are generated randomly by `make setup`, and are never stored in the repository.

## Observability and operations

Every response carries `X-Request-ID` and `X-Trace-ID`. The trace id appears in logs, spans and the database session name, so one request can be followed across the API, the agents and the database. Metrics and trace export are optional. See [docs/OBSERVABILITY.md](docs/OBSERVABILITY.md) and the troubleshooting procedures in [docs/RUNBOOK.md](docs/RUNBOOK.md).

## Project structure

```
.
├── apps/
│   ├── api/                 FastAPI service, migrations, performance scripts
│   └── web/                 React application, browser tests, bundle budget
├── packages/
│   ├── agent_core/          Guards, tools, semantic layer, pipeline, telemetry
│   ├── agents_langgraph/    LangGraph adapter
│   ├── agents_adk/          Google ADK adapter
│   └── benchmark/           Scoring, statistics, fault injection, report
├── data/                    Dataset scripts, semantic layer, golden and probe sets
├── docs/                    Architecture, security, API, runbook, ADRs
├── infra/                   Compose files, proxy configuration, helper scripts
├── tests/                   Backend, agent and migration tests
└── .github/                 CI workflow and Dependabot configuration
```

## Documentation

| Document | Content |
|---|---|
| [docs/SECURITY.md](docs/SECURITY.md) | Controls, review against OWASP, scan results, open items |
| [docs/API.md](docs/API.md) and [docs/COPILOT_API.md](docs/COPILOT_API.md) | Endpoints, errors, streaming events |
| [docs/AGENT_CORE.md](docs/AGENT_CORE.md), [docs/LANGGRAPH.md](docs/LANGGRAPH.md), [docs/ADK.md](docs/ADK.md) | The shared core and both adapters |
| [docs/BENCHMARK.md](docs/BENCHMARK.md) and [docs/COMPARISON.md](docs/COMPARISON.md) | Method and generated comparison |
| [docs/PERFORMANCE.md](docs/PERFORMANCE.md) | Latency budgets, load test, bundle budget, quality gates |
| [docs/OBSERVABILITY.md](docs/OBSERVABILITY.md) and [docs/RUNBOOK.md](docs/RUNBOOK.md) | Signals and troubleshooting |
| [docs/FRONTEND.md](docs/FRONTEND.md) | Design system, pages, tests |
| [docs/DATASET.md](docs/DATASET.md) | Acquisition, schema, quirks |
| [docs/adr/](docs/adr/) | Architecture decision records |

## Known limitations

* **Small model constraints.** A 2B parameter model has limited tool calling and reasoning ability. Both frameworks rely on deterministic tools, guards and a verifier for that reason. Answer quality and latency on a real model are not yet measured.
* **Single model server.** One local model answers one run at a time. Concurrency is handled by a bounded queue, not by parallelism.
* **Benchmark evidence.** The golden question set is not in the repository yet, so quality and reliability results are empty. The Framework Lab and the report state this.
* **Dataset period and language.** The data ends in 2018 and review text is Portuguese. Questions in English rely on the multilingual embedding model.
* **Process local state.** Rate limits, login backoff and response caches are per process.
* **Release items still open.** Python dependencies are not yet locked (`uv.lock`), GitHub Actions are pinned by tag, and the continuous integration workflow has not run on a hosted runner. See [docs/SECURITY.md](docs/SECURITY.md).

## Roadmap

* Record the benchmark on a real model and publish the comparison with its limitations.
* Generate and commit the Python lock file and pin CI actions by hash.
* Expose human approval steps (clarification, free form SQL) in the API and interface.
* Shared stores for rate limits and caches to support several API processes.
* Optional two factor authentication.
* Evaluate additional local models with the bake-off tool.

## Contributing, license and attribution

Contributions are welcome. Use Conventional Commits, keep changes small, add or update tests, and run `make lint`, `make test-db` and `make check-emdash` before opening a pull request. Documentation uses neutral wording and contains no emojis. Report vulnerabilities through a private security advisory on the repository, not in a public issue.

The source code is released under the [MIT License](LICENSE).

**Dataset attribution.** Olist and Andre Sionek, *Brazilian E-Commerce Public Dataset by Olist*, Kaggle, licensed [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/). The dataset is not redistributed here and may not be used commercially.

**Acknowledgements.** LangGraph, Google Agent Development Kit, FastAPI, PostgreSQL and pgvector, MLX, Qwen, BAAI bge-m3, Apache ECharts, React and the many open source projects listed in the lock files.
