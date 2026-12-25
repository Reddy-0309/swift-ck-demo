# Swift Platform v2: architecture

Status: **approved**. Requirements: [PRD.md](PRD.md). Controls: [SECURITY.md](SECURITY.md).
Decision IDs (D-xx) refer to [PRD §13](PRD.md#13-decisions-to-approve).

## 1. Shape

A modular monolith: one API image and one worker image from the same Python codebase, one web build, one
PostgreSQL, one object store. Modules are separated in code, not by network calls. This suits a small team
and keeps publishing, auditing and enqueueing in one database transaction. The worker is the first thing
to scale out, by queue.

```mermaid
flowchart LR
  subgraph Clients
    W["Console and learner web app"]
    F["/field PWA"]
    H["Client host apps, Model B"]
    L["Client LMS, LTI 1.3"]
    I["Client IdP and HRIS, OIDC and SCIM"]
  end
  subgraph Origins
    APP["app.domain: web and /api"]
    CON["*.content.domain: packages and player shell"]
  end
  subgraph Services
    API["API, FastAPI"]
    CG["Content gateway, FastAPI"]
    WK["Worker, OCR, ffmpeg, AI, mail, reports"]
  end
  PG[("PostgreSQL 16, pgvector, job queue")]
  S3[("S3-compatible storage")]
  SM["SMTP"]
  AI["Ollama, optional"]
  W --> APP
  F --> APP
  H --> APP
  L --> APP
  I --> APP
  APP --> API
  W -. iframe .-> CON
  CON --> CG
  API --> PG
  CG --> PG
  CG --> S3
  API -- presign --> S3
  W -- upload and download --> S3
  WK --> PG
  WK --> S3
  WK --> SM
  WK --> AI
```

The **content gateway** is a separate, small app in the API codebase. It has its own process, hostname and
database role, and mounts no management routes. Only the worker can reach an AI adapter.

## 2. What v2 replaces

Read from the prototype at `c4220a8`:

| Prototype | Problem | v2 |
|---|---|---|
| Files in `storage_blobs` and upload chunks as `LargeBinary` | Database growth, slow backups | S3 with presigned multipart upload |
| `lru_cache` of six `ZipFile` objects over full package bytes | Up to 200 MB each in API memory | Worker unpacks to an object prefix; the gateway streams files |
| `schema_sync.py` and `POST /api/admin/bootstrap` | Schema drift; the route is open when demo login is on | Alembic and `app.cli` only |
| JWT secret derived from `DATABASE_URL` | A leaked connection string signs tokens | Explicit secrets, refuse to start |
| 8 h access token; SSO token in the URL fragment | Long exposure, no revocation | 15 min token, server-side session |
| 8 h launch token in the package URL | Leaks through history, logs, referrers | Single-use code, then a host-only cookie |
| Host key as plain SHA-256; host signing secret stored in clear text | Database leak exposes host credentials | Peppered HMAC; sealed signing secret |
| `tenant_id` filters only | One missed filter leaks data | Filters and RLS |
| Audit rows with names, no chain | Not tamper-evident; blocks erasure | Hash chain with `actor_ref` |
| SQLite in the main test path | RLS and locking are untested | PostgreSQL 16 only |

## 3. Repository layout

```text
.
├── CLAUDE.md
├── .claude/
│   ├── settings.json
│   ├── agents/tenant-isolation-reviewer.md
│   └── commands/{new-migration,phase-gate,security-pass}.md
├── .env.example                      # names and generation commands, no usable secrets
├── .github/workflows/ci.yml
├── docker-compose.yml                # api, content, worker, web, postgres, seaweedfs, mailpit, keycloak; profile ai
├── docs/{PRD,ARCHITECTURE,SECURITY,BACKLOG}.md
├── docs/adr/                         # later architecture decisions
├── api/
│   ├── Dockerfile                    # targets: api, content, worker, and dev for local use
│   ├── pyproject.toml
│   ├── alembic.ini
│   ├── migrations/versions/
│   ├── app/
│   │   ├── main.py                   # API app
│   │   ├── content_main.py           # isolated content gateway
│   │   ├── player/                   # player shell that the gateway serves
│   │   ├── worker.py
│   │   ├── cli.py                    # create-tenant, create-admin, seed-demo, audit-verify, rotate-keys
│   │   ├── core/                     # config, db, security, errors, audit, logging, rate limits
│   │   ├── api/
│   │   │   ├── deps.py
│   │   │   └── routes/{identity,studio,learn,knowledge,practice,impact,trust,interop,system}/
│   │   ├── schemas/contracts/        # C1–C5 v1.0
│   │   ├── services/{identity,studio,learn,knowledge,practice,impact,trust,interop}/
│   │   ├── repositories/             # same domains
│   │   ├── models/                   # same domains
│   │   ├── adapters/{storage,mail,ocr,extraction,embedding,media,webhook}/
│   │   ├── jobs/                     # thin handlers that call services
│   │   └── seed/                     # synthetic fixtures, not in the production image
│   ├── benchmarks/                   # B1, B2, B4, gold sets, thresholds
│   └── tests/{unit,integration,rls,contracts,security}/
├── web/
│   ├── package.json
│   ├── src/
│   │   ├── app/                      # router, providers, auth
│   │   ├── design/                   # tokens, primitives, hazard card
│   │   ├── features/{studio,learn,knowledge,practice,impact,trust,admin}/
│   │   ├── field/                    # PWA shell, service worker, encrypted store
│   │   ├── lib/                      # generated API client, i18n, formatting
│   │   └── locales/
│   └── e2e/
├── hosts/{bank,portal}/              # demo hosts for Models A and B
└── infra/
    ├── postgres/                     # role creation
    ├── keycloak/                     # development realm
    └── deploy/                       # provider templates
```

Import rules are checked in CI: routes → services → repositories → models; `services.knowledge.resolve`,
the host routes and the content gateway may not import `adapters.extraction`.

## 4. Tenancy and row-level security

### Database roles

| Role | Used by | Rights |
|---|---|---|
| `swift_owner` | Alembic only | Owns tables; never used at runtime |
| `swift_app` | API | DML under RLS |
| `swift_worker` | Worker | DML under RLS, plus the queue tables |
| `swift_content` | Content gateway | Launch sessions, package file index, tracking writes, under RLS |
| `swift_portfolio` | Portfolio console, separate read-only connection | `SELECT` on `portfolio.*` views only |
| `swift_definer` | `NOLOGIN`; owns lookup functions and portfolio views | Narrow policies on the few tables they read |

No role has `BYPASSRLS`. Cross-tenant reads use explicit policies granted `TO swift_definer`, which also
works on managed databases that restrict that attribute.

### Policy template

```sql
ALTER TABLE learn.courses ENABLE ROW LEVEL SECURITY;
ALTER TABLE learn.courses FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON learn.courses
  USING      (tenant_id = NULLIF(current_setting('app.current_tenant', true), ''))
  WITH CHECK (tenant_id = NULLIF(current_setting('app.current_tenant', true), ''));
```

The tenant is set at the start of each transaction by a SQLAlchemy `after_begin` hook:

```sql
SELECT set_config('app.current_tenant', :tid, true);
```

Checked on PostgreSQL 16 while preparing this document:

| Observation | Consequence |
|---|---|
| `SET LOCAL app.current_tenant = $1` is a syntax error with a bound parameter | Use `set_config(..., true)`; the brief's form would need string formatting |
| After commit the setting reads as `''`, not `NULL` | `NULLIF`; the hook runs for every transaction, not once per request |
| A table owner sees every row unless RLS is forced | `FORCE`, and runtime roles own nothing |
| A plain view returned another tenant's row | `security_invoker = true` |
| A foreign key accepted a parent row from another tenant | Composite foreign keys that include `tenant_id` |

### Before the tenant is known

Sign-in, SSO, SCIM, LTI, host keys, launch codes and the public certificate page start without a signed-in person. Each of
them **names its tenant**: in the form, in the address, or as the first part of the key, code or `state`. The transaction sets that
tenant and then looks the secret up under RLS, so no function needs to read across tenants. A wrong tenant name finds nothing.

People log in to an organisation, found from its subdomain or a short code. `(tenant_id, login_id)` is
unique, and email is optional because many frontline workers have none.

### Swift staff

Staff belong to tenant `swift`. To work for a client they choose it; the API checks `staff_assignments`, sets that
tenant for the transaction and audits the entry. There is no "all tenants" mode for ordinary requests.
The portfolio console reads aggregates through `swift_portfolio`, which cannot read base tables. The views belong to `swift_definer`, which may
read only the columns listed in migration 0021: states, dates, counts and codes, never a name, an address or a text. Training figures need five
people and leave out minors. Staff see the clients they may open, the same list as on the Clients page.

A session setting can be changed by anyone who can run arbitrary SQL as `swift_app`. RLS therefore protects
against missed filters and wrong ids, not against full SQL injection. Bound parameters stay mandatory.

### Exempt tables

`alembic_version`, the queue's own tables, `rate_limit_buckets`, `login_throttles` and `worker_heartbeats`. The two counter
tables are written before the tenant is known and hold only keyed hashes. Job arguments contain ids only, never
content or personal data. `organisations` uses its own `id` in the policy.

## 5. Data model

The main entities. Every tenant table has `id`, `tenant_id`, timestamps, and `row_version` where people edit concurrently.

```mermaid
erDiagram
  ORGANISATION ||--o{ USER : has
  ORGANISATION ||--o{ PROJECT : commissions
  PROJECT ||--o{ MILESTONE : has
  PROJECT ||--o{ DELIVERABLE : produces
  DELIVERABLE ||--o{ REVIEW_COMMENT : receives
  DELIVERABLE ||--o{ SIGN_OFF : receives
  SOURCE_DOCUMENT ||--o{ GUIDE_VERSION : cited_by
  GUIDE ||--o{ GUIDE_VERSION : has
  GUIDE_VERSION ||--o{ LANGUAGE_VARIANT : has
  LANGUAGE_VARIANT ||--o{ APPROVAL : receives
  GUIDE_VERSION ||--o{ MEDIA_ASSET : illustrated_by
  RIGHTS_RECORD ||--o{ MEDIA_ASSET : licenses
  COURSE ||--o{ COURSE_VERSION : has
  COURSE_VERSION ||--o{ COURSE_STEP : contains
  COURSE_STEP }o--o{ GUIDE : links
  COURSE_VERSION ||--o{ ENROLMENT : has
  USER ||--o{ ENROLMENT : holds
  ENROLMENT ||--o{ STEP_ATTEMPT : records
  ENROLMENT ||--o| CERTIFICATE : earns
  SCENARIO ||--o{ SCENARIO_ATTEMPT : has
  HOST_APP ||--o{ HOST_DEPLOYMENT : reports
```

Points that are easy to get wrong:

- **Approvals are rows**, one per decision, holding the content hash that was approved. A constraint
  trigger rejects a reviewer who is the author or translator, or one person approving in two roles.
- **Published rows are protected by a trigger** that rejects updates to content columns, as well as by the service.
- **Courses are versioned.** Learners in progress stay on the version they started unless staff move them.
- **Guides link by guide id**, and the current published version is resolved at read time. Attempts and
  events record the exact version seen.
- **Block order and hazard hashes** are stored, so tier rules can compare versions without parsing text.

### Knowledge rules added in phase 2

These fill gaps the PRD leaves open. Each one takes the stricter reading.

- **Approvals and publishing are separate steps.** After the last approval the version waits, frozen, until an SME
  who did not edit it publishes it. The publish screen first lists what will change.
- **Everyone who edited a draft counts as its author** (`editor_refs`), not only the person who created it.
- **Each submission is a new round.** Approvals from before a return do not count again.
- **Translations belong to one version.** They can be reviewed while the source version is frozen in review, and are
  delivered only once it is published. A new version starts with copies of the old translations as drafts.
- **A correction to an approved translation** is a new revision. The old one is served until the new one is approved.
- **Hazard hash of a translation** covers the source hazard text as well, so changing either asks for a new check.
- **Audience is part of the version**, so changing who may read a guide needs approval like any other change.
- **`suspended`** is a pause an SME can lift. Readers get `WITHDRAWN` with the detail `suspended`.
- **A block without a source passage** needs a written reason before it can be submitted. Reviewers see both.
- **Files from clients are parsed in a separate process** with memory, CPU and time limits and no secrets in its
  environment. OCR is limited to 200 scanned pages for each document.
- **Media records the version it was made from and the version it plays with.** They differ only after a minor revision.

### Studio rules added in phase 5

These fill gaps the PRD leaves open.

- **A project has stages, and its deliverables move through them.** A deliverable moves forward one stage at a time and
  back at any time with a reason. Moving on needs the stage's required tasks done and no open comment on its builds.
- **Two kinds of gate.** A client gate needs a client's sign-off on the newest build of that stage. A release gate needs
  the QA sign-off below. A project always has a release gate before its last stage, the gate of a stage that holds a
  deliverable cannot be changed, and every gate behind a deliverable is checked again on each move, so reordering stages
  does not skip one.
- **A build is a frozen copy with a hash.** Files use the hash of the file; storyboards, courses and guides use the hash
  of their content. A sign-off row holds that hash through a composite foreign key. Any newer build needs a new sign-off.
- **Nobody signs off what they made.** Uploaders and everybody who edited the content count as makers. The service and a
  constraint both check it.
- **Clients see only what was shared.** Client screens have their own endpoints and schemas, which have no field for
  internal notes, tasks or makers. Internal comments exist only in the staff schema.
- **Comments are pinned to a fraction of the page or picture**, a second of a video, or the key of a scene, never to pixels.
- **Who may add files to a build.** Project managers, designers and media producers may upload and preview films and packages,
  because a build can exist before any course uses it. Only `course.manage` can put them in a course.
- **Working time.** Each project has its own timezone, working days, hours and holidays. Stage limits count working days,
  so the PRD's "48 h" discovery is two working days.
- **Change requests** are in scope, billable or taken from the monthly retainer. The last two need a decision by a client
  who did not estimate them before work can start; a constraint repeats this. Approval moves the due dates.
- **Publishing.** A course or guide that belongs to an open project can be published only with a release sign-off on a
  build with exactly its present content. Content outside a project keeps the rules of phases 2 and 4.
- **Workbench drafts** quote their source. The quoted words must be on the cited page. Items without a quote cannot be
  accepted, and an export only ever makes a draft.
- **Localisation** has five states: not started, in progress, in review, approved, outdated. Whoever translated a
  string cannot approve it.
  - Strings are aligned with their source by place and words. A changed source makes its translation outdated and keeps the
    old words for comparison.
  - A missing locked glossary term, or a changed code, number or unit, blocks approval. Whoever wrote a term cannot lock it.
  - XLIFF 1.2 and CSV files are read in the request, up to 900 KB, with the guarded XML parser. A file brings words and never
    an approval. A file that changes nothing changes no state.
  - Approved strings and a complete cultural checklist make subtitles, or a course draft in that language. A course made from
    a project's course joins the project as its own deliverable, with the same gates.
  - The listener of a recording confirms the words, each code and value, and the hazard, one by one.
- **Assets and rights.** Every asset names a rights record. Usage is found by the hash of the file: in lessons, videos, packages
  and the files inside them, and guide media. Nothing can see a song inside a finished film, so people declare that.
  - An asset whose rights have expired blocks publishing a course that contains it and approving guide media. The text of a guide
    holds no assets, so a safety correction is never held up. Published content stays up, and the warning names it.
  - Warnings go out once at 60, 30 and 7 days and on expiry. A new end date starts them again.
  - A recording by a person needs that person's voice release.

### Practice and readiness rules added in phase 6

- **A scenario is scenes, choices and rules.** A choice leads to another scene or ends the practice, and says which rules it meets
  or breaks. Loops are refused, so every way through ends.
- **Every rule cites one block of a guide in effect**, in the language of the scenario. A person writes the scenario, and somebody else with
  `version.review` approves exactly the content and cited words they saw. Service and constraint both check it.
- **Scoring is a fixed table.** A rule is met if a choice met it and none broke it. A rule nobody showed counts as missed. The score is the
  share of rules met; every critical rule must be met to pass. No time, no model, no hidden weight.
- **Two modes.** Assisted gives hints and feedback after each choice. Independent gives neither until the end, and may start at a scene
  that assisted practice does not show. The server holds the place, so a browser never receives the outcome of a choice before it is made.
- **Practice stops with its guidance.** If a cited block is withdrawn or worded differently, the scenario pauses for everyone until a new
  version is approved. Results keep the score, and look up the cited words again each time, so withdrawn words are never shown.
- **Readiness is computed, never typed in.** A course is `ready` when it is published, links at least one guide, every linked guide is in
  effect and no scenario on those guides is paused. It is a `gap` when it is unpublished or none of its guides is in effect, and `partial` in between.
  A path is `ready` when all its courses are, and a `gap` when none is ready or partial.

### Impact rules added in phase 6

- **Figures are counted from the source records each time.** There is no second store of totals that could disagree. People under 18 are left out.
- **Only whole quarters are offered**, in the organisation's time zone, until the end of yesterday. Free dates would let a reader subtract two
  periods that differ by one day.
- **Small groups are hidden** below `SCK_MIN_CELL_SIZE`. In a table with a total, the smallest other group is hidden too, with every group of
  that size. A unit test tries every small table and checks that no hidden group can be worked out, also by somebody who knows the rule.
  A list of courses shows no total of people. A figure of 0 is shown. A share of answers is shown when the group is large enough, even if it is 0 or 100 %.
  What remains: a running quarter grows day by day, so somebody who writes the figures down each day sees changes in large groups.
- **Survey answers carry no person, no time and no order.** A separate receipt says that somebody answered. Answers wait until there are enough
  and join the figures together, on one day. The row and its receipt are written in one transaction, so a database administrator could still link them.
- **Learning** compares the first attempts of the same people at a quiz marked `before` and one marked `after`. Nobody fails the first.
- **Behaviour** compares what managers observed before and after a person finished, and counts who opened a linked guide in the 30 days around it.
  Host systems send no names, so their use is not in that count. Both are shown as association, never as cause.
- **Results** are monthly numbers that the client imports. They stand next to the training on their own axis.
- **Every figure ships with its definition** from `services/impact/definitions.py`. The screen and the PDF show the same words.
- **The quarterly report** is made in the worker by Typst, from the same schemas as the screen, as PDF/UA-1 with structure tags and the language of
  each text. The fonts come with the service, and client text reaches the template as data, never as markup. The table is CSV with one figure per row;
  numbers stay numbers and text cells are escaped. Neither holds survey comments. The report that is due when a quarter ends is made once and announced
  by a message without figures. The words of the report are English; names and questions keep their own language.
- **A manager's team** is the adult learners of the groups they lead. They see who is stuck, observe, and may ask somebody to go on once a week.

- **Metering** (`services/usage.py`). `usage_days` holds one number for each meter and UTC day. Seats, languages and storage are measured by an
  hourly job and keep the highest value of the day; the month shows its highest day. Video minutes and AI credits are added up. Storage is
  what the buckets really hold. One AI credit is 1,000 tokens as the model counts them, also for answers that were thrown away; embeddings
  are not counted. Retainer and billable hours are agreed change requests, in the month of the project's own clock. At 80% and 100% of a plan
  Swift gets one message a month for each meter. Statements can be made again at any time and give the same numbers for a closed month.
- **Complaint clocks** (`services/grievance.py`) are plain functions of `now`. The worker calls them every 10 minutes and an answer calls them
  too, so a late answer is recorded as late even if the worker was down.
- **Erasure walks a written list of tables** in `repositories/privacy.py`. A test plants a name, sign-in name, address and text in many places,
  erases the person and searches every row of every table, the job queue and storage, so a new table that keeps personal data makes it fail
  once the test fills it. Equal files of other people survive, because objects are named by their content.
- **A copy of somebody's data** is a ZIP made in the worker, listed column by column, so a new secret column is not exported by accident.
- **Minors are filtered where events are written**, not where they are read.

### Rules for enquiries and agreements added in phase 7

- `enquiries` and `nda_templates` live in Swift's own organisation; `ndas` and `nda_signatures` in the client's.
- The runtime role may update only the state columns of `ndas`, and only insert into `nda_signatures`. Triggers check that a
  signature carries the hash of the text, comes from somebody other than the sender, and that both exist before `signed`.
- An approved template never changes (trigger). Agreements keep their own copy of the text.
- `users.mfa_due_at` is set at sign-in without a new `row_version`, so an administrator's open form does not go stale.

### Rules for quotations and orders added in phase 7

- Money is `BIGINT` paise. Items and payment steps are JSON with their amounts, fixed when the quotation is sent.
- A trigger on `quotations` compares the whole row except the answer. The runtime role may update only the check columns of
  `purchase_orders`; its trigger compares amount and people with the quotation again.
- Two partial unique indexes ignore orders that were sent back.
- `projects.gated` is false only for projects older than migration 0026. A trigger keeps it so, accepts only a checked order as
  `order_id`, and never lets an exception (`waived_*`) change.

### Rules for invoices added in phase 8

- `billing_settings` lives in Swift's own organisation; `billing_profiles`, `invoices` and `payments` in the client's.
- Triggers let an invoice take only its credit note and its files, a payment only its strike-out, and settings only their approval. They
  also check that the order is `verified`, that payments stay within the total, and that a credited invoice has none.
- The counter of invoices is Swift's, one for each financial year. Issuing switches to Swift's organisation inside the same transaction
  (`tenant_scope`), takes the number, reads the date while the counter is locked, and goes back. `uq_invoices_code` is unique across
  organisations, and not only within one, because the law asks for one series.
- Ageing and the accounting file go through every client in turn, each under its own row-level security. `invoice.manage` in Swift's own
  organisation is enough for that. Opening a client still needs an assignment.
- The PDF is made once by the worker with Typst and kept in private storage under `{tenant_id}/invoices/`.

### Rules for maintenance and tickets added in phase 8

- `care_contracts` holds the delivery of one checked order and the end of its warranty, `care_years` the years that the client ordered.
  `tickets` and `ticket_entries` hold the questions. A year is never changed; invoices for maintenance take their period and price from it.
- `services/support/contracts.py` computes the cover of a day. `tickets.check` stores the result with the kind and the hours, while the year is
  locked, so two estimates cannot use the same hours.
- Triggers and constraints keep the delivery day once a year is ordered, the text of a ticket, and the change request that it became. They also refuse a year that
  overlaps, and a change request for work that the plan includes.
- `/api/support/tickets/{id}` is for Swift. The client reads `/api/client/tickets/{id}`, whose schema has no notes and no hours left.
- The worker looks at every cover each hour and remembers which reminder went out, so each one is sent once.

### Rules for test runs and defects added in phase 8

- `test_cases` belong to a deliverable, `test_runs` and `defects` to a build. `test_results` keep the words and the revision that were tested, so
  a case that changes needs a new result. `defect_entries` is the history, and `defect_pictures` point at checked uploads in private storage.
- A build of the kind `app` has a test address and a version instead of a file. Its fingerprint covers both. The server never opens the address.
- `services/studio/defects.py` decides who may close a defect or make it smaller. `release.py` reads defects and tests as automatic checks, and
  `gate.py` reads the defects again when a deliverable moves on or is published, so one that is found after the sign-off still counts.
- Triggers keep finished runs, their results and the text of a defect, and refuse a run on an old build or by one of its makers.
- Every route needs a capability that only Swift's roles have. Clients see the address and the version of a build, never tests or defects.

### Rules for working together added in phase 8

- `project_messages` have an audience that is part of the row, and the application's database role has no right to change or delete one. Clients
  read messages and notes through their own routes, with answers that have no field for the team's side.
- `task_links` hold dependencies. The service looks for circles while it holds the project's lock, and a trigger looks again.
  `services/studio/tracking.py` decides which steps a waiting task has, so the board, the lists and the API agree.
- `time_entries` are written under the project's lock, and a lock per person and day keeps the limit of 24 hours across projects.
  `projects.hours_closed_on` closes hours; a trigger refuses any change on or before that day.
- `lessons` belong to a client. `shared_lessons` belong to the Swift organisation and are written in the same transaction, as a copy of the words
  without any pointer back. Only the audit trail of the client knows that a lesson was copied.
- The past-work search is plain substring search with the tenant's own RLS, plus one read inside the Swift organisation. It returns at most 50 hits.
- The timeline is drawn in the browser from the tasks. Nothing about it is stored.

### Numbered records

Certificates, tickets, projects, agreements, quotations, invoices and credit notes take their number from a counter row locked with `SELECT ... FOR UPDATE` in
the same transaction. Numbers have no gaps from rollbacks. The lock is held until commit, so it is taken last
and bulk issue runs in the worker.

## 6. Object storage and video

Two private buckets per region: `swift-private` (sources, media, exports) and `swift-content` (unpacked packages, HLS).

```text
swift-private/{tenant_id}/{kind}/{sha256}.{ext}
swift-content/{tenant_id}/packages/{package_id}/{path}
swift-content/{tenant_id}/hls/{video_id}/{rendition}/{segment}
```

Upload flow:

1. The API checks capability, declared size and quota, creates an `uploads` row and returns presigned multipart URLs.
2. The browser uploads straight to a quarantine prefix.
3. The worker checks size, SHA-256, magic bytes and archive limits, then moves the object or rejects it.
4. Only then can the file be used. A sweep deletes abandoned uploads.

Unpacking happens once, in the worker, to storage. Each file gets an index row (path, size, type), so the
gateway serves only known paths and never touches a zip.

Video: the worker builds 360p, 480p, 720p and 1080p HLS, never above the source resolution, plus a
thumbnail and captions. The API checks the viewing session on every playlist request and writes
segment URLs that expire within minutes. The player refreshes the playlist before they expire. A session
heartbeat enforces one active stream. The watermark is a client-side overlay and can be removed by a
determined user.

*Changed in phase 4:* the first draft sent video through the content gateway. Our own player runs no third-party code, so it
stays in the app, where captions, questions and languages already work, and the API serves the playlists. The browser needs Media
Source Extensions, which iPhones have from iOS 17.1. Segments still come straight from storage.

## 7. Playing untrusted packages

SCORM packages are third-party JavaScript. They need an origin that holds nothing of ours, and most also
expect a working origin of their own for `localStorage`.

```mermaid
sequenceDiagram
  participant B as Browser, app.domain
  participant A as API
  participant G as Gateway, pkg-label.content.domain
  B->>A: POST launch for a course step
  A->>A: check enrolment, prerequisites and version
  A-->>B: launch URL with single-use code, 60 s
  B->>G: iframe GET /launch?code=...
  G->>G: consume code, create launch session
  G-->>B: set __Host-launch cookie, 303 to /player
  B->>G: player shell with SCORM API, inner frame loads package
  B->>G: tracking and heartbeat
  G->>G: plausibility checks, store attempt
```

- Each package in each tenant gets its own unguessable subdomain, so packages cannot read each other's
  storage. Production needs a wildcard certificate for `*.content.domain`.
- The player shell and package share that origin because a SCORM package looks for `API` or `API_1484_11` in
  its parent frames, and the browser blocks that lookup across origins.
- `content.domain` is the same *site* as `app.domain`, so `SameSite` alone does not separate them. The
  refresh cookie is `__Host-` prefixed (host-only), and the refresh route also checks `Origin`.
- Inside a client's LMS (LTI), browsers may block cookies in frames. LTI launches open in a new window by default.
- **Cookie:** `__Host-launch` is `SameSite=None; Partitioned`, because a browser may treat the frame as third-party. The
  gateway therefore also checks `Origin` on every write.
- **Codes and cookies name their tenant,** like host keys, so the lookup runs under row-level security and needs no special function.
- **The gateway never decides that a course is complete.** Its database role can read the package index and write attempts and flags,
  and nothing else. The API and the worker turn attempts into progress, so a hostile package cannot reach enrolments or the audit trail.
- **A launch ends soon after its person does.** It lives 15 minutes and is extended only by the signed-in app. Signing out,
  suspension or a second launch of the same step ends it.
- **xAPI and cmi5** ask for a token in the address. They get a fixed placeholder; the cookie is what counts. The gateway understands
  the statements that carry progress and keeps their effect. It is not a general learning record store.
- Tracking accepts the CMI model, xAPI statements and cmi5 verbs for the launched attempt only.
  Implausible results are flagged for a person to check, not rejected, because some authoring tools do
  report odd but honest values.

### Learning rules added in phase 4

- **A course version is a whole document.** Staff edit one draft. Publishing freezes it, together with a copy of its quiz questions.
- **The version is chosen when a person starts,** not when they are enrolled. People who have not started always get the newest one.
- **A step keeps its key across versions,** so staff can move someone to a new version without losing finished steps.
- **Completion is never undone.** A later attempt can raise the best score but cannot lower it or reopen the step.
- **Prerequisites form one graph** together with the order of courses in each path. A change that closes a cycle is refused.
- **A rule enrols a person once.** If staff remove that person, the rule does not add them again.
- **Reminders** are decided by the date and hour in the tenant's timezone and sent at most once each: a week before, a day before
  and once after the due date.
- **Instructors see only people in groups they teach.**
- **A live session is a course step.** Seats are given out under a lock on the session row. When a seat is freed, the first person on
  the waiting list gets it in the same transaction.
- **The check-in code changes every 20 seconds** and the one before it still works. It counts only for a signed-in person
  who has a seat. Staff can correct attendance with a reason, which is audited. A correction never undoes a completed step.
- **Certificates** are numbered per tenant from a locked counter row, inside the transaction that completes the course. A rule applies to
  completions after it was set. The public page shows the first name and initials, course, organisation, dates, number and state.
- **Rewards are off** until a client turns them on, and count from that day. The team list needs a person's own consent and at least
  `min_cell_size` people. Minors never get points, badges or streaks.

### Talking to other systems (added in phase 4)

- **One outbound client** makes every request to an address that a client gave us (SSO, LTI, webhooks): HTTPS only, public addresses only,
  connected to the address that was checked, no redirects, small answers, short time limits. `SCK_PRIVATE_ORIGIN_MAP` allows a
  container such as Keycloak in development; staging and production refuse to start with it.
- **SSO** starts at the client's settings or at its own address. The answer comes back to our address with a single-use `state`, tied to
  the browser by a cookie.
- **SCIM 2.0** has users and groups, `eq` filters and `PATCH`. A group can fill a learner group. Deleting a person ends their sessions,
  frees the sign-in name and keeps the learning record.
- **LTI 1.3** opens courses in a new window, because browsers block our cookie inside another site's frame. Choosing a course works
  inside the frame, with a partitioned cookie. Grades and class lists go through the worker.
- **Webhooks** are signed with HMAC-SHA256 over the event id, the time and the body, and hold ids, never names. A failed call is tried six times in
  about an hour. `410 Gone` stops it. Chat tools plug in through the same adapter interface; none is certified yet.
- **Client addresses:** with `SCK_PORTAL_DOMAIN=learn.example.com` the client `acme` also has `https://acme.learn.example.com`. Links in
  mail, QR codes and certificates use it. A sign-in belongs to one address, so a person who signed in at the common address signs
  in again at the client's own.

## 8. Knowledge resolve

```mermaid
flowchart TD
  Q["C1 request and verified identity"] --> E["Published, effective versions in tenant"]
  E --> P["Role and applicability filter, deterministic"]
  P -->|"restricted only"| N["not_permitted: RESTRICTED_ROLE"]
  P --> X{"Free-text query?"}
  X -->|no| K["Context-key match"]
  X -->|yes| R["Normalise, retrieve, score, fuse"]
  R --> T{"Above threshold and clear winner?"}
  T -->|"below"| Z["abstain: NO_APPROVED_MATCH or WITHDRAWN"]
  T -->|"two close"| C["need_context: AMBIGUOUS_CONTEXT"]
  T -->|yes| V{"Language approved?"}
  K --> V
  V -->|no| G["abstain: LANGUAGE_NOT_APPROVED"]
  V -->|yes| O["answer: stored blocks, word for word, with citation"]
```

Permission comes before ranking, so a score can never reveal a restricted guide. The answer is copied from
the stored version. No model writes text. The matcher can search the source language as well, but the
answer is only ever in the requested, approved language.

### Rules for context keys (added in phase 3)

- A key the guide lists is a match. A key the guide leaves empty neither matches nor excludes it. A key the guide lists
  with other values excludes it. An asset and an equipment model are one subject: naming either one excludes a guide that
  is tied to different equipment.
- `situation_code` is strict. If the request names a situation, only guides for that situation can answer. If no guide has
  it, the reply is `NO_APPROVED_MATCH` with the detail `situation_not_covered`.
- A guide tied to a situation or to equipment that the request did not name never answers from keys alone. The reply
  is `AMBIGUOUS_CONTEXT` and lists the missing key.
- With several matches, the guide that matches the most keys answers. A tie is `AMBIGUOUS_CONTEXT`.
- `RESTRICTED_ROLE` is returned only for exact keys, or for a guide opened by its key, because then the caller already
  knows what it asked for. A free-text search that would have found a restricted guide gets the reply it would get if
  the guide did not exist.
- `WITHDRAWN` follows the same order: it is considered only when no live guide answers, and only for a guide the person
  could have read.

**Retrieval.** `ts_rank` is not BM25, and PostgreSQL 16 has no built-in BM25. PostgreSQL's text parser also splits Indian
scripts at vowel signs in some locales. v2 uses its own index:

1. each approved text is split into terms when it is approved or published, in the same transaction, and stored as one
   row per term, with an index on tenant and language;
2. a question fetches only rows of versions this person may read. **Term statistics are counted over those rows**, not
   over the tenant, so a restricted guide cannot influence a score, an abstention or a spelling correction;
3. BM25 is computed in Python over the requested language and the guide's own language;
4. each term also has a sound key, which is the same for "parcel", "parsal" and `ಪಾರ್ಸೆಲ್`, so Hinglish, Tanglish and Tenglish
   queries match native script;
5. codes such as `CV-1000` must match exactly. A question that names a code no readable guide has gets no answer;
6. embeddings are optional and off by default. They only choose between guides that the words find equally good. They
   never let a guide in, because no threshold for them has been calibrated.

If the embedding service is slow or down, resolve continues with words only. Thresholds are calibrated on half of the gold
set and stored in the repository with the index version. The other half is reported separately. After a change of index
version the worker rebuilds the index, and `python -m app.cli reindex` does it at once.

**Events.** Each request writes one C5 event in the same transaction. It holds the keys, never the question. A question that
got no answer is also kept in `knowledge_needs`, without any reference to the person, after long numbers, addresses and
links are masked.

**Model A.** A zip with content, manifest and an Ed25519 signature over the manifest, which lists the SHA-256 of
every file, `key_id`, `issued_at` and `expires_at` (default 30 days, at most 90). Only guides without an audience can be exported,
as text without media. Public keys stay in `core.signing_keys` and are served at `GET /api/package-keys`, so rotation keeps old
packages valid. The CLI can revoke a key. The package itself is stored at `swift-private/{tenant_id}/packages/{package_id}.zip`.
A small reference verifier ships with `hosts/`, and gives the same guide for the same context keys as the API does. Expiry depends
on the host running it and on a correct clock.

A package is `current`, `stale` (a newer text exists) or `withdrawn_content`. The status is worked out from the guides at the
moment of asking. A paused guide counts as withdrawn content until it is resumed.

**Model B.** The host sends its API key and a signed user claim (≤ 300 s, `jti`). The `jti` is inserted under a
unique constraint; a duplicate is refused. The claim is an HS256 token with the host's id as issuer. The key carries its
tenant, so the lookup runs under row-level security like any other. A role in the claim counts only if an administrator listed
it for that host. A host can report which package it runs, and Swift answers with that package's status.

| Request | Headers | Body |
|---|---|---|
| `POST /api/host/knowledge` | `X-Swift-Key`, `X-Swift-User` (the claim) | C1; `host_app_id` is the application's id |
| `POST /api/host/deployments` | `X-Swift-Key` | `package_id`, `host_version` |

## 9. Background work

**Choice: `procrastinate`**, a PostgreSQL-backed queue. Its documentation describes deferring a job on an existing
connection, so a state change and its job commit together, and it provides retries, locks and periodic tasks.
Its schema is installed through Alembic. P1.7 proves this with the project's SQLAlchemy sessions first. If it does not
fit, the fallback is a small `SKIP LOCKED` table behind the same `jobs.enqueue()` function.

| Queue | Work | Notes |
|---|---|---|
| `critical` | withdrawal effects, session and key revocation | never shares workers with heavy jobs |
| `default` | mail, reminders, webhooks, imports, audit checkpoints | |
| `documents` | scanning, OCR, extraction, workbench drafts, review pages | CPU and memory limits, no network except storage and the AI adapter |
| `media` | HLS, slides, thumbnails | low concurrency |
| `reports` | QBR, exports, DSAR bundles | |
| `retention` | purge and erasure | dry run first |

- Delivery is at least once, so handlers are idempotent.
- Retries use exponential backoff with jitter. Exhausted jobs go to a failed list with an alert and manual retry.
- One organisation runs at most two jobs at once in each queue for long work (`documents`, `media`, `reports`, `retention`), so one large import does not delay everyone.
- Reminders store the tenant's IANA timezone and the intended local time, so daylight-saving changes are handled.
- The worker writes a heartbeat that `/api/health/ready` checks.

## 10. Offline field app

```mermaid
stateDiagram-v2
  [*] --> Verified: synced online
  Verified --> Offline: connection lost
  Offline --> Verified: reconnect, purge, then sync
  Offline --> Locked: offline limit passed
  Locked --> Verified: reconnect and check
```

- **It is the worker's choice.** A copy is made only after "Keep guides on this phone", because phones and computers are shared. It holds one
  language at a time. Swift people working in a client keep nothing.
- A small service worker of our own (`web/src/sw.js`) keeps the app itself. It never touches `/api`. Guides and text lessons go to IndexedDB,
  encrypted with AES-GCM using a non-extractable WebCrypto key for each copy.
- **What that protects:** data left behind after logout (the key is deleted) and casual inspection. It does not protect
  against someone using an unlocked phone with a live session.
- The app shows "Checked X ago". Offline limits follow D-06; text lessons get the 14 days of a LOW guide. Time is counted from the
  server's clock at the last check. The app also remembers the latest time it has seen: a clock that goes back locks everything until the
  next connection. A clock turned back while the app is closed, to a time after it was last open, cannot be noticed.
- **A connection does four things in this order:**
  1. `POST /api/field/sync` says what the phone holds and returns everything it may hold now, with a stamp of each text.
  2. The phone deletes whatever is not on that list or has another stamp. This happens before anything new is stored.
  3. It fetches what is missing, twenty at a time. A sync that stops half way goes on from there.
  4. `POST /api/field/finish` uploads what was read and done offline, and says what the phone holds now.
- The full list is compared every time instead of a list of withdrawals with a version. It is short, and it also covers a changed audience, a
  withdrawn language and a course that ended.
- Queued progress carries an id that is counted once, and its age instead of a time, because the phone's clock may be wrong. The server
  decides: completion is never undone, and quizzes and assessments cannot be taken offline. Recordings and pictures need a connection.
- Guides for certain roles only are never kept; the app says how many. Browsers may delete offline storage, especially on iOS. A copy belongs to
  the session, which lives in a cookie, so the service still knows about it and the app tells the worker that it is gone.
- Signing out, a revoked session and another person signing in all delete the copy. Signing out without a connection deletes it at once and
  ends the session at the next connection.
- After a withdrawal, reviewers see who opened the version, and which phones still hold it and have not connected since.

## 11. Regions

Each region is a separate **cell**: its own database, bucket, worker and secrets, from the same images.
`SCK_REGION` names the cell, and production refuses to activate a tenant whose region differs (D-04).

| Region | Use |
|---|---|
| `ap-south-1` | India; the first and only cell in Phases 1–6 |
| `me-central-1`, EU, US | Metadata and demo data now; a cell when a client needs it |

In development, tenants from other regions can run in one cell and show a "residency not enforced" banner.
A portfolio view across cells would exchange aggregates only and is not part of this build.

## 12. Audit chain

Each tenant has its own chain. In the transaction that makes the change, the service locks the tenant's
`audit_heads` row, computes the entry and advances the head:

```text
entry_hash = SHA-256(prev_hash || canonical_json(seq, tenant_id, at, actor_ref, action, entity, details))
```

- Runtime roles can insert and select, not update or delete.
- A chain alone cannot show that the newest entries were cut off, or that someone rewrote the whole chain. The
  worker writes each head to a write-once (Object Lock) bucket every hour, and `app.cli audit-verify` checks against it.
- `actor_ref` is a random id on the user record. Erasing the person leaves the reference and the hash intact.
- The lock makes governed writes in one tenant sequential. That is acceptable for approvals and sign-ins, so
  learning events and resolve events stay out of this chain and go to the analytics tables.
- Retention removes old entries only up to a stored checkpoint, so the rest still verifies.

## 13. Frontend

One React app with route-level code splitting: console, learner, `/field` and review portal. TanStack Query
holds server state. The API client is generated from OpenAPI.

- **Design tokens:** neutral surfaces, one brand colour per tenant, and fixed semantic colours for hazards that
  tenant branding cannot change. A brand colour below 4.5:1 is refused with a suggested alternative.
- **Type:** Noto Sans families, subset by script and loaded by language, so a Kannada worker does not download Arabic.
- **RTL:** `dir` follows the content language; the interface and a guide can differ. Tests render key screens both ways.
- **Hazard card:** colour, icon, type label and text. An outdoor mode raises contrast and size on `/field`.

## 14. Configuration and environments

Settings are read once at start and validated. The secrets that must exist are in [SECURITY.md §4](SECURITY.md#4-secrets-and-keys).

| Setting | Purpose |
|---|---|
| `SCK_ENVIRONMENT` | `development`, `test`, `staging`, `production` |
| `SCK_REGION` | Cell name |
| `SCK_DATABASE_URL`, `SCK_PORTFOLIO_DATABASE_URL` | Runtime connections; migrations use a separate URL |
| `SCK_APP_ORIGIN`, `SCK_CONTENT_DOMAIN` | Must be different hosts |
| `SCK_PORTAL_DOMAIN` | Own address for each client. The content domain must not be below it |
| `SCK_PRIVATE_ORIGIN_MAP` | Development only: private addresses that SSO, LTI and webhooks may use |
| `SCK_S3_ENDPOINT`, `SCK_S3_BUCKET_*` | Any S3-compatible service |
| `SCK_SMTP_*`, `SCK_SENTRY_DSN`, `SCK_OTEL_ENDPOINT` | Integrations |
| `SCK_EXTRACTOR`, `SCK_OLLAMA_URL` | `heuristic` by default |
| `SCK_MIN_CELL_SIZE` | Default 5 |

**Local images.** MinIO no longer publishes community images. Compose uses SeaweedFS pinned by digest, behind generic
`SCK_S3_*` settings, so another server can replace it (D-05, [ADR 0002](adr/0002-local-object-storage.md)).

**Deployment order:** back up, migrate as `swift_owner`, deploy the worker, deploy the API and gateway, deploy the web. Migrations
stay compatible with the previous release, so a rollback needs no schema change.

## 15. Health, monitoring and recovery

| Endpoint | Checks |
|---|---|
| `/api/health/live` | Process responds |
| `/api/health/ready` | Database, storage and migration head: failure returns 503. Worker heartbeat and SMTP: reported as degraded, still 200, so a mail outage does not take the site down |
| `:9100/metrics` | A port of its own in the API, the worker and the gateway (`SCK_METRICS_PORT`). Never published, so no route of the app can show it |

- JSON logs carry a correlation id from request to job. Tenant id is logged; personal data is not. Libraries may only warn, and a filter
  removes mail addresses, tokens, query strings and telephone numbers from their lines.
- **Metrics** (Prometheus): requests by route pattern, answers of the knowledge service by outcome, jobs, audit entries by action, and the queue, which
  the worker reads when it is asked. Labels hold names from our code or an organisation id, never an address or a person.
- **Traces** (OpenTelemetry, `SCK_OTLP_ENDPOINT`): one span for a request and one for each job it caused, with the number of database
  queries and their time. No SQL, no addresses, no messages of errors.
- **Error reports** (Sentry, `SCK_SENTRY_DSN`): each report is built again from a list of allowed fields: error types, places in the
  code, the correlation id, the organisation and the job. Messages, variables, requests and people are never sent. The
  browser sends none.
- Rules, their tests and a dashboard are in `infra/monitoring`; what to do for each alert is in [RUNBOOKS.md](RUNBOOKS.md).
- `audit.verify` reads every audit chain each night and compares it with the write-once copies.
- Alerts: resolve errors and abstention rate, queue age, failed jobs, replay attempts, RLS or permission errors, missed
  deadlines (people get mail before one is missed), audit verification failure, storage growth.
- Point-in-time recovery and versioned buckets, with a restore test before launch and every quarter. After a
  restore, the erasure list is applied again before the system opens.

**After a restore:** keep the site and the worker stopped; run `alembic upgrade head`, then `python -m app.cli audit-restored`,
`python -m app.cli erase-again` and `python -m app.cli audit-verify`; start the worker and open the site. `audit-restored` puts the
numbers of the lost audit entries into each chain and into the audit bucket, because the copies of those entries are still there and
would otherwise report a cut chain for ever. `erase-again` prints how many people it erased. It can run again without harm. The audit
bucket must not be rolled back together with the database, because it holds the list.

## 16. Capacity

Planning assumptions: 2,000 concurrent learners sending a heartbeat every 30 s is about 67
requests per second, the largest steady load. Heartbeats update one launch-session row and write no
audit entry. Resolve is expected below 20 requests per second. Video bytes come from storage or a CDN, not
the API. Transcoding is the main variable cost and is metered per tenant.

`python -m benchmarks.load --gate` measures this: 50 organisations, 50,000 learners and half a million earlier events, with
heartbeats at 67, questions at 20, pages at 50 and sign-ins at 3.4 requests per second. In December 2026, four API processes
answered 95% within 60 ms, on four processors that the database and the callers shared. The target is 500 ms. The same computer still
met the target at 1.6 times this load, and no longer at 1.8 times. Two processes failed at 1.2 times: **run one for each processor.**

**Requests at once.** Each API process works on 3 requests together, and on 4 more that wait for a client's sign-in service, a
learning system or storage. The others wait up to 10 seconds, then get 503 with `Retry-After`. Two reasons, both found by the
load test: a request holds its database connection while its answer waits for a thread, so without a limit all threads can wait
for connections that never come back; and many Python threads in one process slow each other down, so that at 1.6
times the target load, 95% of answers took 1,063 ms with 20 at once and 316 ms with 3. **For more capacity, add processes, not requests at once.** A process uses at most 20 connections.
