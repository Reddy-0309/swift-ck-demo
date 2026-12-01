# Host demos

Two demonstration applications that embed Swift knowledge through the host API:

- `/bank` — Tamarind core-banking help panel (role-scoped guidance for branch staff)
- `/portal` — Nadu residence certificate e-form (live governed help; the income-proof review is officer-only)

The browser never holds a host key. Each page calls its own server, which signs a short-lived claim
and calls Swift server-to-server.

```bash
pip install -r requirements.txt
SWIFT_API_URL=http://localhost:8000 SCK_SEED_HOST_SECRET=<same value the Swift API was seeded with> \
  uvicorn app:app --port 9000
```

Credentials come from `HOST_<KEY>_KEY` / `HOST_<KEY>_SECRET` (for example
`HOST_CORE_BANKING_HELP_KEY`), or are derived from `SCK_SEED_HOST_SECRET`.
