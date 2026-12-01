# Runbook

## Deploy

1. Provision PostgreSQL 16. Set `SCK_DATABASE_URL=postgresql+psycopg://user:pass@host/db`.
2. Set `SCK_JWT_SECRET` to a long random value (the app refuses to start in production without it).
3. Run the container image (`docker/entrypoint.sh` applies `alembic upgrade head`, then serves).
4. Set `SCK_CORS_ORIGINS` to the web origin if the web app is hosted separately.
5. Persist `SCK_STORAGE_DIR` (uploads, generated slides and audio).

Hosted demo only: `SCK_SEED_DEMO_DATA=true SCK_DEMO_LOGIN=true` seeds synthetic data on first
start and allows the demo accounts. Leave both off for real tenants.

## Web on Vercel

Build `web/` (`npm run build`). `web/vercel.json` rewrites `/api/*` to the hosted API: replace `YOUR-API-HOST` with its origin. The API must run on
a container host; it needs Tesseract and large uploads that serverless functions can't provide.

## Operations

- Health: `GET /api/health`.
- Migrations: `alembic upgrade head`; `alembic check` confirms models and migrations agree.
- Reset demo data (non-production): `python -m app.manage reset`.
- Rotate a host key from Integrations in the console; the old key stops working immediately.
- Backups: back up PostgreSQL and the storage directory together.

## Troubleshooting

- 403 on every request after sign-in: the `X-Org` working organisation doesn't match the user.
- Guide answers "not approved in the worker's language": the language variant is not approved yet.
- Package shows `stale`: a newer version was published; export and redeploy the package.
- Package shows `withdrawn_content`: a version in the package was withdrawn; export a new one.
