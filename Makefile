.PHONY: setup db-native db-up db-down db-migrate data-download data-verify data-validate data-reference \
        data-load data-sample data-embed data-sentiment data-topics data-eval data-nlp \
        db-seed api https perf-db perf-seed perf test test-db lint check-emdash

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

db-migrate:
	cd apps/api && uv run alembic upgrade head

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

https:
	./infra/scripts/local_https.sh run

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
