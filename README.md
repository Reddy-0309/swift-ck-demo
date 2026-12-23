# Swift Platform (v2)

A multi-tenant e-learning operating system for Swift Solution Pvt Ltd.

Phase 1, the foundation, is built: people can sign in, work in the right organisation and nowhere else, and every
governed action is recorded. Studio, Learn, Knowledge and Impact follow in later phases.

| Read | For |
|---|---|
| [docs/PRD.md](docs/PRD.md) | What is built, for whom, and the open decisions |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | How it is built |
| [docs/SECURITY.md](docs/SECURITY.md) | Threats and controls |
| [docs/BACKLOG.md](docs/BACKLOG.md) | Phases, slices and acceptance criteria |
| [docs/adr/](docs/adr/) | Decisions made while building |

> All organisations and people in the demo data are fictional. The translations of the interface are drafts. A
> native speaker must review them before real use.

## Run it

You need Docker with Compose 2.24 or later. No settings file is needed: secrets are generated for your computer.

```bash
docker compose up --build -d --wait
```

```bash
docker compose run --rm api python -m app.cli seed-demo
```

The second command prints the demo password and the authenticator secret of the Swift administrator. They are shown only
once. Add the secret to an authenticator app to sign in as `admin`.

| Address | What |
|---|---|
| http://localhost:8080 | The platform |
| http://localhost:8025 | Outgoing mail |
| http://localhost:8180 | Keycloak, used for single sign-on in a later phase |

| Organisation code | Sign-in name | Try |
|---|---|---|
| `swift` | `admin` | Open a client, add people, give staff access, check the audit trail |
| `retail` | `client.admin` | The same people screen, limited to one client |
| `retail` | `worker.kn` | The interface in Kannada on a phone |

Other clients: `logistics`, `bank`, `manufacturing`, `healthcare`, `egov`.

To remove everything, including the data and the generated secrets:

```bash
docker compose down --volumes
```

## Test it

The commands for lint, types and tests are in [CLAUDE.md](CLAUDE.md#commands). For the browser tests, start the stack, then set
the two values that `seed-demo` printed:

```bash
cd web && E2E_PASSWORD='...' E2E_ADMIN_SECRET='...' npm run e2e -- --trace off
```

An authenticator code works once, so wait 30 seconds before you run them again. Automated accessibility checks find only part
of the problems. Before a release, also check by hand with a screen reader (NVDA and TalkBack), at 200 % text size, and with a
native reader of each language.

## Put it in production

1. Create the secrets with `python -m app.cli gen-secrets` and store them in a secret manager. [.env.example](.env.example)
   lists every setting. The process refuses to start if one is missing, weak or reused.
2. Create the database roles with [infra/postgres/01-roles.sh](infra/postgres/01-roles.sh).
3. Run `alembic upgrade head` as `swift_owner`, then deploy the worker, the API, the content gateway and the web.
4. Create the first people with `python -m app.cli create-tenant` and `create-admin`. There is no web page for this.

Serve the content gateway from a different domain than the app, and end TLS in front of both. The production images do not contain
the demo data.
