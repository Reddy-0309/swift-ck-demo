#!/bin/sh
# Rehearses a restore and the change of every key, on the running local stack with demo data:
#
#   sh infra/rehearsal/run.sh
#
# It restores into a second database and a second audit bucket, and removes both at the end.
# What it cannot show: point-in-time recovery, which belongs to the hosting account. See docs/DEPLOYMENT.md.
set -eu
cd "$(dirname "$0")/../.."
steps=infra/rehearsal/steps.py

sql() { docker compose exec -T postgres psql -qAt -U postgres -v ON_ERROR_STOP=1 "$@"; }
live() { docker compose run --rm -T --no-deps api python "$@"; }
# The same image and secrets, but the database is the copy.
copy() {
  docker compose run --rm -T --no-deps \
    -e SCK_DATABASE_URL="postgresql://swift_app:${SWIFT_APP_PASSWORD:-dev-only-app}@postgres:5432/swift_rehearsal" \
    -e SCK_WORKER_DATABASE_URL="postgresql://swift_worker:${SWIFT_WORKER_PASSWORD:-dev-only-worker}@postgres:5432/swift_rehearsal" \
    -e SCK_MIGRATION_DATABASE_URL="postgresql://swift_owner:${SWIFT_OWNER_PASSWORD:-dev-only-owner}@postgres:5432/swift_rehearsal" \
    -e SCK_S3_BUCKET_AUDIT=swift-audit-rehearsal \
    api "$@"
}
clean() { sql -c 'DROP DATABASE IF EXISTS swift_rehearsal WITH (FORCE)'; }
trap 'copy python - bucket remove < $steps; clean; docker compose exec -T postgres rm -f /tmp/rehearsal.dump' EXIT

echo "1. A person exists, a backup is made, and then the person is erased"
person=$(live - person "rehearsal-$(date +%s)" < $steps | tail -1)
docker compose exec -T postgres pg_dump -U postgres -Fc -f /tmp/rehearsal.dump swift
live - erase "$person" < $steps

echo "2. The backup is restored"
began=$(date +%s)
clean
sql -c 'CREATE DATABASE swift_rehearsal'
# Roles, passwords and the rights on the database itself are not in the backup.
docker compose exec -T -e POSTGRES_DB=swift_rehearsal postgres sh /docker-entrypoint-initdb.d/01-roles.sh > /dev/null
docker compose exec -T postgres pg_restore -U postgres --exit-on-error -d swift_rehearsal /tmp/rehearsal.dump
copy alembic upgrade head
copy python - bucket copy < $steps
copy python - named "$person" present < $steps
copy python - chain "cut, because its copies are newer" < $steps

echo "3. The restore is recorded, people erased since the backup are erased again, the audit chains are checked"
copy python -m app.cli audit-restored
copy python -m app.cli erase-again
copy python - named "$person" erased < $steps
copy python -m app.cli audit-verify
echo "  ok: ready to open after $(($(date +%s) - began)) s"

echo "4. Every key is changed"
copy python - keys < $steps
echo "The rehearsal succeeded."
