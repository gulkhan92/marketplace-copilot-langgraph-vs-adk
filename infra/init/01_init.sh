#!/bin/bash
# Creates roles, extensions and schemas. Idempotent. Runs automatically on first start of an
# empty Docker volume, and can be run by hand against any PostgreSQL instance (see
# infra/scripts/native_postgres.sh). Required variables: POSTGRES_DB, APP_OWNER_PASSWORD,
# APP_USER_PASSWORD, APP_FULL_PASSWORD, AGENT_RO_PASSWORD, AGENT_REVIEWS_PASSWORD. Connection variables PGHOST, PGPORT and PGPASSWORD
# are honored when set.
set -euo pipefail

psql -v ON_ERROR_STOP=1 --username postgres --dbname "$POSTGRES_DB" \
  -v owner_pw="$APP_OWNER_PASSWORD" -v user_pw="$APP_USER_PASSWORD" -v ro_pw="$AGENT_RO_PASSWORD" \
  -v full_pw="$APP_FULL_PASSWORD" -v rev_pw="$AGENT_REVIEWS_PASSWORD" <<'SQL'
SELECT format('CREATE ROLE app_owner LOGIN PASSWORD %L', :'owner_pw')
 WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_owner') \gexec
SELECT format('CREATE ROLE app_user LOGIN PASSWORD %L NOBYPASSRLS', :'user_pw')
 WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') \gexec
SELECT format('CREATE ROLE agent_ro LOGIN PASSWORD %L NOBYPASSRLS', :'ro_pw')
 WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'agent_ro') \gexec

-- app_full serves requests of roles that may read every row (admin, analyst, viewer). It
-- inherits the privileges of app_user, owns nothing, and bypasses Row Level Security, which
-- keeps unrestricted analytics queries free of per-row policy checks. The API selects it only
-- for those roles. Sellers always use app_user, which the policies restrict.
SELECT format('CREATE ROLE agent_reviews LOGIN PASSWORD %L NOBYPASSRLS', :'rev_pw')
 WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'agent_reviews') \gexec
SELECT format('CREATE ROLE app_full LOGIN PASSWORD %L BYPASSRLS IN ROLE app_user', :'full_pw')
 WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_full') \gexec

-- analytics_reader owns the unscoped copy of the analytics views (schema analytics_full) that
-- app_full reads. It cannot log in. Views run with their owner's privileges, so the owner must
-- bypass Row Level Security for the copy to be free of policy checks.
SELECT 'CREATE ROLE analytics_reader NOLOGIN BYPASSRLS'
 WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'analytics_reader') \gexec
GRANT analytics_reader TO app_owner;

CREATE EXTENSION IF NOT EXISTS vector;

ALTER DATABASE :"DBNAME" OWNER TO app_owner;
GRANT CONNECT ON DATABASE :"DBNAME" TO app_user, agent_ro, app_full, agent_reviews;

CREATE SCHEMA IF NOT EXISTS raw       AUTHORIZATION app_owner;
CREATE SCHEMA IF NOT EXISTS core      AUTHORIZATION app_owner;
CREATE SCHEMA IF NOT EXISTS analytics AUTHORIZATION app_owner;
CREATE SCHEMA IF NOT EXISTS rag       AUTHORIZATION app_owner;
CREATE SCHEMA IF NOT EXISTS app       AUTHORIZATION app_owner;
CREATE SCHEMA IF NOT EXISTS analytics_full AUTHORIZATION analytics_reader;
CREATE SCHEMA IF NOT EXISTS lg        AUTHORIZATION app_owner;
CREATE SCHEMA IF NOT EXISTS adk       AUTHORIZATION app_owner;

GRANT USAGE ON SCHEMA core, analytics, rag, app, lg, adk TO app_user;
GRANT USAGE ON SCHEMA analytics TO agent_ro;
GRANT USAGE ON SCHEMA rag TO agent_reviews;
GRANT USAGE ON SCHEMA analytics_full TO app_full;
GRANT USAGE ON SCHEMA core, rag TO analytics_reader;
GRANT USAGE ON SCHEMA analytics_full TO analytics_reader;
SQL
