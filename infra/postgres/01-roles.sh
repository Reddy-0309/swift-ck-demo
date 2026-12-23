#!/bin/sh
# Creates the database roles in docs/ARCHITECTURE.md §4. Safe to run again.
# Needs a superuser connection. Passwords come from the environment.
set -eu
: "${SWIFT_OWNER_PASSWORD:?}" "${SWIFT_APP_PASSWORD:?}" "${SWIFT_WORKER_PASSWORD:?}"
: "${SWIFT_CONTENT_PASSWORD:?}" "${SWIFT_PORTFOLIO_PASSWORD:?}"
DB="${POSTGRES_DB:-swift}"
psql -v ON_ERROR_STOP=1 -U "${POSTGRES_USER:-postgres}" -d "$DB" \
  -v db="$DB" -v owner_pw="$SWIFT_OWNER_PASSWORD" -v app_pw="$SWIFT_APP_PASSWORD" \
  -v worker_pw="$SWIFT_WORKER_PASSWORD" -v content_pw="$SWIFT_CONTENT_PASSWORD" \
  -v portfolio_pw="$SWIFT_PORTFOLIO_PASSWORD" <<'SQL'
SELECT format('CREATE ROLE %I NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE', r)
FROM unnest(ARRAY['swift_owner','swift_app','swift_worker','swift_content','swift_portfolio','swift_definer']) r
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r) \gexec
ALTER ROLE swift_owner LOGIN PASSWORD :'owner_pw';
ALTER ROLE swift_app LOGIN PASSWORD :'app_pw';
ALTER ROLE swift_worker LOGIN PASSWORD :'worker_pw';
ALTER ROLE swift_content LOGIN PASSWORD :'content_pw';
ALTER ROLE swift_portfolio LOGIN PASSWORD :'portfolio_pw';
ALTER ROLE swift_definer NOLOGIN;
-- The migration role may hand functions to swift_definer.
GRANT swift_definer TO swift_owner;
REVOKE ALL ON DATABASE :"db" FROM PUBLIC;
GRANT CONNECT, CREATE ON DATABASE :"db" TO swift_owner;
GRANT CONNECT ON DATABASE :"db" TO swift_app, swift_worker, swift_content, swift_portfolio;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT USAGE, CREATE ON SCHEMA public TO swift_owner;
CREATE EXTENSION IF NOT EXISTS vector;
SQL
