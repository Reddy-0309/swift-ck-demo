# Swift Platform (v2)

A multi-tenant e-learning operating system for Swift Solution Pvt Ltd.

Five phases are built. The foundation: people sign in, work in the right organisation and nowhere else, and every governed
action is recorded. Swift Knowledge: a client manual becomes a reviewed guide with translations, slides, audio and diagrams.
Delivery: workers find approved guidance on a phone, and client applications get it over an API or in signed packages.
Swift Learn: courses with packages, quizzes, videos and live sessions, certificates, sign-in with the client's own accounts, and
the client's own look and address. Swift Studio: client projects from the first form to the released course, with client review,
change requests, conversion of documents, translation and rights. Practice, analytics and hardening follow in later phases.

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
| http://*.content.localhost:8081 | Uploaded packages. The platform opens these addresses in a frame; there is no page to visit |
| http://localhost:8091 | Demo client application of the bank, see [hosts/](hosts/README.md) |
| http://localhost:8092 | Demo client application of the delivery company |
| http://localhost:8025 | Outgoing mail |
| http://logistics.clients.localhost:8080 | The same platform at the client's own address and in its colours. Works for every client code |
| http://localhost:8180 | Keycloak, which plays the client's identity provider |

| Organisation code | Sign-in name | Try |
|---|---|---|
| `swift` | `admin` | Open a client, add people, give staff access, check the audit trail |
| `swift` | `designer` | Open Navdhara Logistics and continue the draft of "Standard parcel pickup" |
| `swift` | `sme`, `hazard` | Open Kaveri Cooperative Bank or Tungabhadra Engineering and see what waits under Reviews |
| `swift` | `bilingual` | Open Navdhara Logistics and review a sample translation |
| `swift` | `media` | Add a rights record, then slides or a diagram for a published guide |
| `retail` | `client.admin` | The same people screen, limited to one client |
| `logistics` | `worker.kn` | Find guidance: choose English, "Keep on this phone", then switch the network off and reload |
| `swift` | `pm` | Portfolio, and Usage and plans: one client is above its plan |
| `retail` | `client.admin` | Complaints: one new, one waiting for an answer; and Privacy |
| (none) | (none) | http://localhost:8080/complaint takes a complaint without an account |
| `swift` | `admin` | In a client: Applications (keys) and Packages (signed copies) |
| `logistics` | `lead` | Courses, question sets, packages, videos, groups, enrolment rules and CSV import |
| `logistics` | `worker.kn` | Learning: a course with a package and a quiz, and a video that asks a question |
| `logistics` | `trainer` | Mark handed-in work, once `lead` has made a group with this instructor |
| `logistics` | `lead` | Live sessions with a check-in code, certificates, skills, motivation and questions |
| `logistics` | `client.admin` | Settings: look, sign-in, learning systems and webhooks |
| `swift` | `pm` | Open Navdhara Logistics: Projects, a brief to finish, a board, a shared build and a change that waits for the client |
| `swift` | `designer` | In the same client: Conversion (a document as proposals) and Translation (texts, files, glossary) |
| `swift` | `media` | In the same client: Assets, and where rights that end soon are used |
| `swift` | `qa` | The release check of a build. Nobody who worked on the build can release it |
| `logistics` | `reviewer` | Work to review: comments on a shared build, and the decision about a change |
| `retail` | `worker.kn` | Find guidance on a phone, with the interface in Kannada |

Other clients: `logistics`, `bank`, `manufacturing`, `healthcare`, `egov`.

To sign in with an organisation account, open the address of `logistics`, choose "Use my organisation account" and use `sso.worker`
with the password `dev-only-sso`. That account exists only in the local Keycloak.

### Draft with a local model

Fixed rules draft guides by default. To use a model on your own computer, start Ollama, fetch a model and name it:

```bash
docker compose --profile ai up -d ollama
```

```bash
docker compose exec ollama ollama pull qwen3:8b
```

```bash
SCK_LLM_URL=http://ollama:11434 SCK_LLM_MODEL=qwen3:8b docker compose up -d --wait
```

A model only suggests which passages belong in a draft. Its text must be in the document word for word, and people still approve
every guide.

Word matching finds guides by default. A local embedding model (`SCK_EMBED_URL`, `SCK_EMBED_MODEL`) can help to choose between
guides that match equally well. It never adds a guide that the words do not match.

To remove everything, including the data and the generated secrets:

```bash
docker compose down --volumes
```

### Monitoring

Metrics are always there. To see them, with traces and a dashboard:

```bash
SCK_OTLP_ENDPOINT=http://jaeger:4318 docker compose --profile monitoring up -d --wait
```

Open the dashboard at <http://localhost:3000/d/swift-service>, alerts at <http://localhost:9090/alerts> and traces at
<http://localhost:16686>. [docs/RUNBOOKS.md](docs/RUNBOOKS.md) says what to do for each alert.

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
4. After an upgrade that changes the search index, run `python -m app.cli reindex`. The worker also does this each hour.
5. Create the first people with `python -m app.cli create-tenant` and `create-admin`. There is no web page for this.

If the package signing key leaks, run `python -m app.cli revoke-package-key <key id>` and set a new key. Packages signed with a
replaced key stay valid until they expire; packages signed with a revoked key do not.

**Content gateway.** Uploaded packages are other people's code, so they get their own host names and their own credentials:

- Point `*.<SCK_CONTENT_DOMAIN>` at the `content` service, with a wildcard certificate. Never serve it on the app's host name.
- Give it the `swift_content` database role (`SCK_CONTENT_DATABASE_URL`) and a storage key that can only read the
  `swift-content` bucket. It needs no other secret.
- Set `CONTENT_ORIGINS=https://*.<SCK_CONTENT_DOMAIN>` on the web container, so that the app may show these frames.

**Client addresses.** To give each client its own address, set `SCK_PORTAL_DOMAIN` and point `*.<SCK_PORTAL_DOMAIN>` at the web container
with a wildcard certificate. Keep `SCK_CONTENT_DOMAIN` outside it. Without this setting everyone uses `SCK_APP_ORIGIN`.

**Storage.** Both buckets stay private. Allow cross-origin `PUT` and `GET` from the app's origin and the client addresses, and expose the `ETag` header:
browsers upload files and read video segments directly with short-lived signed addresses.

**Worker.** Converting a video needs `ffmpeg` (in the image) and free disk space of about three times the video at `/work`.

End TLS in front of the app and the gateway. The production images do not contain
the demo data.
