#!/bin/sh
set -e
# Apply migrations, then serve. The app seeds synthetic demo data itself on first start
# when SCK_SEED_DEMO_DATA=true (and, in production, SCK_DEMO_LOGIN=true).
alembic upgrade head
exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}" --proxy-headers \
  --workers "${WEB_CONCURRENCY:-2}"
