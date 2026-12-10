#!/bin/bash
# Creates the performance database (default marketplace_perf) on the native PostgreSQL started
# by native_postgres.sh, with the same roles, schemas and grants. Idempotent.
set -euo pipefail
cd "$(dirname "$0")/../.."
set -a; . ./.env; set +a
BIN="$(brew --prefix postgresql@17)/bin"
export PATH="$BIN:$PATH" PGHOST=127.0.0.1 PGPORT="${POSTGRES_PORT:-5433}" PGPASSWORD="$POSTGRES_SUPERUSER_PASSWORD"
export POSTGRES_DB="${PERF_DB:-marketplace_perf}"
psql -U postgres -d postgres -tAc "SELECT 1 FROM pg_database WHERE datname='$POSTGRES_DB'" | grep -q 1 \
  || createdb -U postgres "$POSTGRES_DB"
bash infra/init/01_init.sh
echo "Performance database ready: $POSTGRES_DB"
