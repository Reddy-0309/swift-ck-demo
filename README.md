# Swift Platform (v2)

A multi-tenant e-learning operating system for Swift Solution Pvt Ltd.

The foundation: people sign in, work in the right organisation and nowhere else, and every governed
action is recorded. Swift Knowledge: a client manual becomes a reviewed guide with translations, slides, audio and diagrams.
Delivery: workers find approved guidance on a phone, and client applications get it over an API or in signed packages.
Swift Learn: courses with packages, quizzes, videos and live sessions, certificates, sign-in with the client's own accounts, and
the client's own look and address. Swift Studio: client projects from the first form to the released course, with client review,
change requests, conversion of documents, translation and rights. Swift Impact: practice in scenarios, numbers and reports that show what training changed. Trust and
operations: privacy requests, complaints, retention, usage and plans, guides and lessons without a connection, and monitoring.

| Read | For |
|---|---|
| [docs/PRD.md](docs/PRD.md) | What is built, for whom, and the open decisions |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | How it is built |
| [docs/SECURITY.md](docs/SECURITY.md) | Threats and controls |
| [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) | Installing, upgrading and restoring |
| [docs/RUNBOOKS.md](docs/RUNBOOKS.md) | What to do for each alert, after an incident and to change a key |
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
once. Add the secret to an authenticator app to sign in as `admin`. If a later version adds a demo person to
an existing demo, only that person gets the newly printed password.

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
| `logistics` | `worker.kn` | Practice: a scenario with consequences, and help from an approved guide on the way |
| `logistics` | `client.admin` | Impact: 90 days of training, use of guides and business figures, and a report as PDF or CSV |
| `logistics` | `manager` | My team, with who is ready for which task |
| `logistics` | `client.admin` | Privacy: requests, consent of parents, holds and how long data is kept |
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
| `swift` | `sales` | Enquiries; in Tungabhadra Engineering: Agreements and Quotations |
| `manufacturing` | `client.admin` | Quotations: accept the offer and place a purchase order |
| `swift` | `finance` | In that client: compare the order with the quotation, then Invoices. In Swift: Billing, with sample settings |
| `logistics` | `client.admin`, `lead` | Support: a warranty that ends in a week, a year to order (administrator only) and three tickets |
| `swift` | `pm` | In Navdhara Logistics: Support, with a ticket that nobody compared with the plan yet and one outside it |
| `swift` | `designer` | In Navdhara Logistics: Conversion (a document as proposals) and Translation (texts, files, glossary) |
| `swift` | `media` | In the same client: Assets, and where rights that end soon are used |
| `swift` | `qa` | The release check of a build. Nobody who worked on the build can release it |
| `swift` | `qa` | In Navdhara Logistics: Projects, Parcel report app, Tests and defects: a defect that waits for its retest on the newest version |
| `swift` | `pm`, `designer` | In the same client: Projects, then Messages, Meetings, Timeline, Hours and Lessons of the running project; and Past work |
| `logistics` | `reviewer` | Work to review: comments on a shared build, the decision about a change, messages and shared meeting notes |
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

A person may upload ten files an hour, so a third full run within an hour can stop with "Too many attempts". Automated
accessibility checks find only part of the problems. Before a release, also check by hand with a screen reader (NVDA and
TalkBack), at 200 % text size, and with a native reader of each language.

## Put it in production

[docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) covers the first installation, upgrades and restoring a backup. To try the production images and
settings on this computer:

```bash
sh infra/deploy/try.sh
```

If the package signing key leaks, run `python -m app.cli revoke-package-key <key id>` and set a new key. Packages signed with a
replaced key stay valid until they expire; packages signed with a revoked key do not. Other keys are in [docs/RUNBOOKS.md](docs/RUNBOOKS.md).
