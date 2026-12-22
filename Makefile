.PHONY: setup db-native db-up db-down db-migrate data-download data-verify data-validate data-reference \
        data-load data-sample data-embed data-sentiment data-topics data-eval data-nlp \
        copilot-client bench bench-report web-install web-dev web-build web-test web-e2e web-lighthouse lg-setup lg-ask adk-setup adk-ask adk-evalset llm-up llm-smoke ask bakeoff db-seed api api-stand-in https perf-db perf-seed perf test test-db lint check-emdash

PY = uv run python

setup:
	./infra/scripts/gen_env.sh
	uv sync --all-packages

db-up:
	docker compose --env-file .env -f infra/docker-compose.yml up -d --wait

db-native:
	./infra/scripts/native_postgres.sh start

db-down:
	docker compose --env-file .env -f infra/docker-compose.yml down

# Schema migrations, then the LangGraph checkpoint tables (schema lg), which the checkpointer
# creates itself with setup().
db-migrate:
	cd apps/api && uv run alembic upgrade head
	$(MAKE) lg-setup adk-setup

lg-setup:
	uv run python -m agents_langgraph.checkpoint setup

data-download:
	$(PY) data/scripts/download_dataset.py

data-verify:
	$(PY) data/scripts/download_dataset.py --verify-only

data-validate:
	$(PY) data/scripts/validate_dataset.py

data-reference:
	$(PY) data/scripts/build_reference.py

SOURCE ?= raw
data-load:
	$(PY) data/scripts/load_warehouse.py --source $(SOURCE)

db-seed:
	cd apps/api && uv run python -m marketplace_api.seed

api:
	cd apps/api && uv run python -m marketplace_api

# The API with a scripted stand-in for the model (demos and browser tests; not a measurement).
api-stand-in:
	uv run python infra/scripts/stand_in_api.py

https:
	./infra/scripts/local_https.sh run

llm-up:
	./infra/scripts/llm_up.sh

llm-smoke:
	uv run python -m agent_core.smoke

# Usage: make ask Q="What was GMV in 2017?" ROLE=analyst
ROLE ?= analyst
ask:
	uv run python -m agent_core.pipeline "$(Q)" --role $(ROLE)

# Usage: make copilot-client EMAIL=analyst@example.com Q="What was GMV in 2017?" FW=adk
# (set COPILOT_PASSWORD; add GOLDEN=gq-004 instead of Q, or COMPARE=1)
FW ?= langgraph
copilot-client:
	uv run python infra/scripts/copilot_client.py --email $(EMAIL) --framework $(FW) --mode $(MODE) \
	  $(if $(GOLDEN),--golden $(GOLDEN),"$(Q)") $(if $(COMPARE),--compare)

# ADK session tables (schema adk). The service also creates them on first use.
adk-setup:
	uv run python -m agents_adk.session setup

# Usage: make adk-ask Q="What was GMV in 2017?" ROLE=analyst MODE=A
adk-ask:
	uv run python -m agents_adk "$(Q)" --role $(ROLE) --mode $(MODE) --stream --persist

# The ADK evalset from the golden set, for `adk eval` and `adk web`.
adk-evalset:
	uv run python -m agents_adk.evalset

# Usage: make lg-ask Q="What was GMV in 2017?" ROLE=analyst MODE=A
MODE ?= A
lg-ask:
	uv run python -m agents_langgraph "$(Q)" --role $(ROLE) --mode $(MODE) --stream --persist

# Full benchmark: every cell (framework x mode x temperature), the fault suite, cold start and
# memory, stored in app.benchmark_*, exported to docs/benchmarks/, then the report.
# Needs the golden set (make data-eval), the database and the model server (make llm-up).
# Options: BENCH_ARGS="--modes A B --persistence postgres --limit 20".
# STUB=1 uses a scripted stand-in model: it checks the plumbing and is labelled not a measurement.
bench:
	uv run python -m benchmark run $(if $(STUB),--stub) $(BENCH_ARGS)

# Rebuilds docs/COMPARISON.md, the charts and docs/benchmarks/latest.json from the stored results.
bench-report:
	uv run python -m benchmark report

# Runs the dev split against the candidates. Needs the golden set (make data-eval) and a server.
bakeoff:
	uv run python -m agent_core.bakeoff --split dev \
	  --candidate "qwen=mlx-community/Qwen3.5-2B-OptiQ-4bit" \
	  --launch "mlx-openai-server launch --model-path {model} --model-type lm --port {port}"

perf-db:
	./infra/scripts/perf_db.sh

perf-seed:
	cd apps/api && POSTGRES_DB=marketplace_perf uv run python -m perf.seed_perf

perf:
	cd apps/api && POSTGRES_DB=marketplace_perf uv run python -m perf.bench

data-sample:
	$(PY) data/scripts/build_sample.py

data-embed:
	uv run --extra nlp --package marketplace-data python data/scripts/embed_reviews.py

data-sentiment:
	uv run --extra nlp --package marketplace-data python data/scripts/score_sentiment.py

data-topics:
	uv run --extra nlp --package marketplace-data python data/scripts/cluster_reviews.py

data-eval:
	$(PY) data/scripts/build_eval_sets.py

data-nlp: data-embed data-sentiment data-topics

test:
	uv run pytest -m "not db"

test-db:
	TEST_POSTGRES_PORT=$${TEST_POSTGRES_PORT:-5434} uv run pytest -m db

lint:
	uv run ruff check . && uv run ruff format --check .

check-emdash:
	$(PY) infra/scripts/check_no_emdash.py

# Frontend (apps/web): React 19, Vite, Tailwind. See docs/FRONTEND.md.
web-install:
	cd apps/web && npm ci && npx playwright install chromium

web-dev:
	cd apps/web && npm run dev

web-build:
	cd apps/web && npm run build

web-test:
	cd apps/web && npm test

web-e2e:
	cd apps/web && npm run e2e

web-lighthouse:
	apps/web/scripts/lighthouse.sh
