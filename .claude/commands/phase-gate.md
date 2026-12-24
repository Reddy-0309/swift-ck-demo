---
description: Check a finished phase against its Definition of Done
argument-hint: <phase number>
---
Check phase $ARGUMENTS against `docs/BACKLOG.md`.

1. List every slice in the phase and its acceptance criteria.
2. For each criterion, name the test that proves it. Mark it MISSING if there is none.
3. Run the backend, web, migration, RLS and benchmark commands in `CLAUDE.md`, then
   `docker compose up --build` from an empty volume.
4. Compare the database with the RLS rules: list every table without forced RLS that is not in
   `RLS_EXEMPT_TABLES`.
5. Report a table of criterion, evidence and status, then failures with their output, then what was
   not run. Do not call the phase complete while anything is missing or failing.

Do not start the next phase. Wait for the user's approval.
