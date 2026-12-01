#!/bin/bash
# Creates roles, extensions and schemas. Idempotent. Runs automatically on first start of an
# empty Docker volume, and can be run by hand against any PostgreSQL instance (see
# infra/scripts/native_postgres.sh). Required variables: POSTGRES_DB, APP_OWNER_PASSWORD,
# APP_USER_PASSWORD, AGENT_RO_PASSWORD. Connection variables PGHOST, PGPORT and PGPASSWORD
# are honored when set.
set -euo pipefail

psql -v ON_ERROR_STOP=1 --username postgres --dbname "$POSTGRES_DB" \
  -v owner_pw="$APP_OWNER_PASSWORD" -v user_pw="$APP_USER_PASSWORD" -v ro_pw="$AGENT_RO_PASSWORD" <<'SQL'
SELECT format('CREATE ROLE app_owner LOGIN PASSWORD %L', :'owner_pw')
 WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_owner') \gexec
SELECT format('CREATE ROLE app_user LOGIN PASSWORD %L NOBYPASSRLS', :'user_pw')
 WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') \gexec
SELECT format('CREATE ROLE agent_ro LOGIN PASSWORD %L NOBYPASSRLS', :'ro_pw')
 WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'agent_ro') \gexec

CREATE EXTENSION IF NOT EXISTS vector;

ALTER DATABASE :"DBNAME" OWNER TO app_owner;
GRANT CONNECT ON DATABASE :"DBNAME" TO app_user, agent_ro;

CREATE SCHEMA IF NOT EXISTS raw       AUTHORIZATION app_owner;
CREATE SCHEMA IF NOT EXISTS core      AUTHORIZATION app_owner;
CREATE SCHEMA IF NOT EXISTS analytics AUTHORIZATION app_owner;
CREATE SCHEMA IF NOT EXISTS rag       AUTHORIZATION app_owner;
CREATE SCHEMA IF NOT EXISTS app       AUTHORIZATION app_owner;
CREATE SCHEMA IF NOT EXISTS lg        AUTHORIZATION app_owner;
CREATE SCHEMA IF NOT EXISTS adk       AUTHORIZATION app_owner;

GRANT USAGE ON SCHEMA core, analytics, rag, app, lg, adk TO app_user;
GRANT USAGE ON SCHEMA analytics TO agent_ro;
SQL
