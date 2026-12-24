---
description: Review the current diff against docs/SECURITY.md
---
Review the current branch diff against `docs/SECURITY.md` and the invariants in `CLAUDE.md`.

Check each changed route for: declared capability, object-level tenant check, input limits, rate limit,
audit entry and safe errors. Check each changed table for the RLS rules. Check for secrets, tokens in
URLs, PII in logs or audit details, unsafe archive or XML handling, unescaped CSV, and any path from
runtime delivery to an AI adapter.

Report only problems you can explain with a concrete failure: file and line, how it is reached, impact,
fix. Order by severity. Say what you did not review. Do not edit files.
