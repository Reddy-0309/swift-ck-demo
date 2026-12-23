---
description: Create and check an Alembic migration
argument-hint: <what changes>
---
Create an Alembic migration for: $ARGUMENTS

1. Change the models, then autogenerate, then read and correct the generated file by hand.
2. For each new tenant table include: `tenant_id NOT NULL`, `UNIQUE (tenant_id, id)`, composite foreign
   keys, `ENABLE` and `FORCE ROW LEVEL SECURITY`, a policy with `USING` and `WITH CHECK`, grants to the
   runtime roles, and indexes that start with `tenant_id`.
3. Check lock impact on large tables: build indexes `CONCURRENTLY`, add constraints `NOT VALID` and then
   validate, backfill in the worker.
4. Destructive change? Split it: stop using the column now, drop it in a later release.
5. Run upgrade from empty, upgrade from the previous head with seed data, downgrade one step, and
   `alembic check`.
6. Add leak tests for the new tables.
