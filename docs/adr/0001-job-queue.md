# 0001: procrastinate for background jobs

**Status:** accepted, phase 1

**Decision.** Background jobs use `procrastinate`, stored in the same PostgreSQL database.

**Why.** A job must exist exactly when the change that caused it is committed. `procrastinate` can enqueue on the
connection of the open transaction, so a rollback leaves no job (`tests/integration/test_jobs_uploads.py`). It also needs no
extra service.

**Consequences.**
- Its tables have no `tenant_id` and are on the RLS exempt list. Job arguments hold ids only, never personal data.
- Its migrations are part of our Alembic history, as a line that ends just before `0001_foundation`. An upgrade of the
  library needs a new migration in the same release.
- A job can run twice after a crash, so every job must be idempotent.
