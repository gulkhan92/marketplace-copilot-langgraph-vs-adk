#!/bin/bash
# Alternative to Docker: run a project-local PostgreSQL 17 (Homebrew, with pgvector) on
# port ${POSTGRES_PORT} using the data directory .pgdata. Creates the main and the test
# database and applies the same init script as the Docker image.
# Usage: infra/scripts/native_postgres.sh start|stop|status
set -euo pipefail
cd "$(dirname "$0")/../.."
set -a; . ./.env; set +a
BIN="$(brew --prefix postgresql@17)/bin"
DATA="$PWD/.pgdata"
PORT="${POSTGRES_PORT:-5433}"

case "${1:-start}" in
  start)
    if [ ! -d "$DATA" ]; then
      printf '%s\n' "$POSTGRES_SUPERUSER_PASSWORD" | "$BIN/initdb" -D "$DATA" -U postgres \
        --auth=scram-sha-256 --pwfile=/dev/stdin -E UTF8 >/dev/null
    fi
    "$BIN/pg_ctl" -D "$DATA" -o "-p $PORT -c listen_addresses=127.0.0.1" -l "$DATA/server.log" -w start || true
    export PGHOST=127.0.0.1 PGPORT="$PORT" PGPASSWORD="$POSTGRES_SUPERUSER_PASSWORD"
    export PATH="$BIN:$PATH"
    for db in "$POSTGRES_DB" "${POSTGRES_DB}_test"; do
      psql -U postgres -d postgres -tAc "SELECT 1 FROM pg_database WHERE datname='$db'" | grep -q 1 \
        || createdb -U postgres "$db"
      POSTGRES_DB="$db" bash infra/init/01_init.sh
    done
    echo "PostgreSQL ready on 127.0.0.1:$PORT (databases: $POSTGRES_DB, ${POSTGRES_DB}_test)"
    ;;
  stop) "$BIN/pg_ctl" -D "$DATA" stop ;;
  status) "$BIN/pg_ctl" -D "$DATA" status ;;
esac
