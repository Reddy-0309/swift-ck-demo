# Deployment

How to install Swift Platform, upgrade it and get it back after a failure. `sh infra/deploy/try.sh` follows this page on one computer
with stand-ins for the hosting account, and CI runs it for every change. Read it next to the page: it holds every command.

## 1. What you need

| From the hosting account | Requirements |
|---|---|
| PostgreSQL 16 with `pgvector` | TLS. **Point-in-time recovery with 35 days of history**: the recovery point target is 15 minutes, which daily backups do not reach. `max_connections` of at least 20 × API processes + 60 |
| S3-compatible storage, three buckets | All private. `swift-private` and `swift-content` with versioning, old versions deleted after 35 days. **`swift-audit` with Object Lock in compliance mode** for 7 years |
| Two storage keys | One for the platform: read, write, list and delete in the first two, and only read, write and list in `swift-audit`. One for the content gateway: **only read `swift-content`** |
| Mail | SMTP with STARTTLS and a sign-in, from a domain with SPF, DKIM and DMARC |
| Names and certificates | See below |
| A Linux host with Docker, or a container platform | For the target load (2,000 people at work): 4 processors and 8 GB for the API and web, 4 processors and 8 GB for the worker, plus disk of three times the largest video at `/work` |

Everything of one client region stays in that region: database, storage, mail and host. Each region is an installation of its own (D-04).

**Names.** Three, and the last one must be a **different registered domain**, because it shows other people's code:

| Name | Points at | Certificate |
|---|---|---|
| `learn.example.com` | the edge | `certificates/app.pem` and `app.key`, for this name and the next |
| `*.learn.example.com`, one address for each client | the edge | |
| `*.example-content.com`, uploaded packages | the edge | `certificates/content.pem` and `content.key` |

**Storage from the browser.** Allow cross-origin `PUT` and `GET` on `swift-private` and `swift-content` from `https://learn.example.com` and
`https://*.learn.example.com`, allow every request header and expose `ETag`. Browsers upload and play video directly.

## 2. Images

```bash
export SWIFT_RELEASE=2.0.0
docker build --target api     -t swift-api:$SWIFT_RELEASE     api
docker build --target worker  -t swift-worker:$SWIFT_RELEASE  api
docker build --target content -t swift-content:$SWIFT_RELEASE api
docker build                  -t swift-web:$SWIFT_RELEASE     web
```

Use images whose CI run passed. For a registry, set `SWIFT_IMAGES=registry.example.com/swift` and tag them with that name.
Never deploy the target `dev`: it holds the demo data.

## 3. Settings

All of this is in `infra/deploy`. Git ignores the files you create there.

1. Copy each `env/*.env.example` to the same name without `.example`, and fill it in. Each service gets only what it needs: the
   owner of the database only runs migrations, and the content gateway gets no platform secret.
2. Make the platform's four secrets and put them into `env/secrets.env`. Keep a copy in the secret manager, not only on the host:
   **without `SCK_FERNET_KEY` a restored database cannot open its sealed values.**

   ```bash
   docker run --rm swift-api:$SWIFT_RELEASE python -m app.cli gen-secrets
   ```

3. Write `.env` with `SWIFT_RELEASE`, `APP_HOST`, `PORTAL_DOMAIN`, `CONTENT_DOMAIN`, `STORAGE_ORIGIN` (where browsers reach storage) and
   `API_PROCESSES` (one for each processor of the API).
4. Put the certificates into `certificates/`, owned by root with mode 600.
5. For a storage service other than AWS, set `SCK_S3_ENDPOINT` in `common.env` **and** `content.env`.
6. Check. It prints every problem at once, and the services refuse to start with the same list.

   ```bash
   docker compose run --rm --no-deps cli check-config
   ```

`SCK_TRUSTED_PROXY_HOPS=2` fits this layout: the edge, then nginx in `web`. **If you put a CDN or load balancer in front, count it too.**
Too low, and everybody shares one address and its limits; too high, and a caller can invent an address.

## 4. First installation

```bash
# As the database superuser, once. Set the five SWIFT_*_PASSWORD variables and PGHOST first.
POSTGRES_DB=swift sh infra/postgres/01-roles.sh
```

```bash
cd infra/deploy && docker compose run --rm migrate
```

```bash
docker compose up -d --wait
```

```bash
docker compose run --rm cli create-tenant swift "Swift Solution"
```

```bash
docker compose run --rm cli create-admin swift first.admin "Full Name" --email admin@example.com
```

There is no web page for the first administrator. The command sends an invitation, or prints a one-time code if there is no address. A
second factor is required at the first sign-in. Clients are then added in the app, or with `create-tenant` and `create-admin`.

**Check:** the app opens; `/api/health/ready` answers 200; the invitation arrives; the certificate of
`https://anything.example-content.com/launch` is right and the answer is 401; a package opens; a video uploads and plays.

## 5. Monitoring

- Metrics are on port 9100 of `api`, `worker` and `content`, inside the network `back` only. **Never publish this port.** Start your Prometheus
  in that network, with the files in `infra/monitoring`, and **connect Alertmanager to something that wakes a person**. Without that, no alert reaches anyone.
- `SCK_OTLP_ENDPOINT` takes traces and `SCK_SENTRY_DSN` error reports. Both send only allowed fields, but choose a region that fits the clients.
- Watch `https://learn.example.com/api/health/ready` from outside as well.
- What to do for each alert is in [RUNBOOKS.md](RUNBOOKS.md).

## 6. Upgrade

1. Note the time, for a recovery to this point.
2. Set the new `SWIFT_RELEASE` in `.env`, and `docker compose run --rm migrate`. The release that runs works with the new schema.
3. `docker compose up -d --wait worker`, then the same with `api content web`.
4. If the notes of the release mention the search index: `docker compose run --rm cli reindex`.

**Back:** set the old `SWIFT_RELEASE` and repeat step 3. Do not run migrations backwards.

## 7. Restore

Target: at most 15 minutes of work lost, open again within 4 hours. `sh infra/rehearsal/run.sh` rehearses these steps, and the change of every
key, on the local stack. **Rehearse on the real hosting account before the first client and every quarter**, because only that shows its point-in-time recovery.

1. Stop everything that writes: `docker compose stop edge api worker content`.
2. Recover the database to a **new** instance, at the last good moment. Keep the old one.
3. Do not roll back `swift-audit`. It holds the list of erased people and the copies of the audit trail. The other two buckets are only rolled back if files were lost.
4. Run `infra/postgres/01-roles.sh` on the new instance, and change the address in `env/*.env`.
5. In this order:

   ```bash
   docker compose run --rm migrate
   ```

   ```bash
   docker compose run --rm cli audit-restored
   ```

   ```bash
   docker compose run --rm cli erase-again
   ```

   ```bash
   docker compose run --rm cli audit-verify
   ```

6. `docker compose up -d --wait`. Tell clients which period was lost. The lost audit numbers stand in the trail of each organisation.

## 8. On another platform

The images need nothing but their settings. Keep these properties:

- **Two public host groups, two services.** The content domain reaches only `content`, and `content` never answers on the app's domain.
- The web image forwards `/api/` to `API_UPSTREAM`, so the API needs no public address.
- File systems are read-only except `/tmp`, and `/work` for the worker. All run as an ordinary user.
- Several copies of `worker` are fine: scheduled work still runs once.
- Migrations are a release step with their own credentials, never part of the start of a service.
- For more load, add API processes. Each uses at most 20 connections; see [ARCHITECTURE §16](ARCHITECTURE.md#16-capacity).

### The demo on Vercel

`vercel.json` describes a **demo with synthetic data only**. It is not a way to run the platform for a client, because it does not keep every
property above:

| Part | Where | What differs |
|---|---|---|
| `web` and `api` | Services of one Vercel project; Vercel sends `/api/` to `api` | Both receive the settings of the whole project, so `web` also holds secrets |
| `worker` | An always-on daemon, only on the production address of the project | Shares those settings. The free plan stops it when its monthly quota is used |
| Database | The database `swift_platform` in the Neon project `swift-knowledge-db`, in the United States | The first prototype's data stays beside it, in the database `neondb`. **PostgreSQL 18**: Vercel offers no choice. CI tests 16; the API suite also passed once on 18.7. Free: 100 compute hours a month, which an always-on worker uses in about 400 hours. Then the database stops until the next month |
| Storage | The same Neon project, also in the United States | One storage key for all buckets, and no enforced Object Lock on `swift-audit` |
| `content` | **Not deployed** | It needs a wildcard on a registered domain of its own. Uploaded packages do not open. They are never served from the app's address instead |
| Mail | None | Messages stay in the queue and fail |

Rules for it:

- `SCK_ENVIRONMENT=staging`. Production refuses synthetic data, and that stays so.
- `PORT=8080`, `WEB_CONCURRENCY=1` (one API process starts faster after a pause), `API_UPSTREAM=127.0.0.1:9` (the web image must not forward anything itself), `SCK_TRUSTED_PROXY_HOPS=1`, and
  `SCK_CONTENT_DOMAIN=content.invalid`.
- Do **not** connect the database to the project in the dashboard. That gives every part the owner's password, which passes row-level security.
  Each part gets the address of its own role instead.
- `SCK_MIGRATION_DATABASE_URL` is **never** a setting of the project. Roles, migrations and `seed-demo` run from a sandbox that is deleted
  afterwards. Use the direct database address: the pooled one refuses the options that the API sends.
- The site is the Vercel project `swift-ck-demo`. The parts run in `iad1`, near the database. Data of a real client may not be put there.
- `STORAGE_ORIGIN` and `SCK_S3_PUBLIC_ENDPOINT` are the storage address. `swift-private` needs a CORS rule that allows `GET` and `PUT` from the
  app's address and shows the `ETag` header.
- A push of this branch deploys nothing (`git.deploymentEnabled`). Someone starts each deployment. **Until this branch is merged, a push to
  `main` puts the first prototype back at that address.**
- The demo password is given to people one by one and is not written in this repository.

## 9. Before the first client

The list in [SECURITY §11](SECURITY.md#11-before-go-live) must be complete.
