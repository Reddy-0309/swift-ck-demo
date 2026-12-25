# Swift Platform v2: delivery backlog

Status: **phases 1 to 7 approved**, phase 8 begun. Work stops for review at the end of every phase.

Each slice goes from database to screen where it has a screen. **Accept** lists what must be true.
**Test** lists the main proof. Slices are in build order.

## Definition of done

Every slice:

- acceptance criteria covered by tests that ran on PostgreSQL 16, with no skipped tests;
- cross-tenant leak tests for each new table, route, job and storage path;
- `ruff`, `mypy`, ESLint and TypeScript clean; `alembic check` clean;
- each new screen passes axe, keyboard use, 320 px width and RTL;
- audit entries and capability checks in place;
- documents updated if behaviour differs from them.

Every phase, in addition: `docker compose up --build` works from empty volumes, and `/phase-gate <n>` has no missing item.

## Changes from the brief

| Change | Reason |
|---|---|
| Audit chain moves from Phase 2 to P1.6 | Sign-in, user and tenant changes in Phase 1 must be audited |
| CI, health probes and basic mail move from Phase 6 to Phase 1 | Every phase needs CI; invitations and resets need mail |
| A minimal rights record moves from Phase 5 to P2.8 | Media cannot be approved without a rights id |
| Contracts v1.0 are built in P2.1 | Guide versions must be able to produce them |
| Axe, keyboard and RTL checks run in every phase | Fixing accessibility at the end costs more |
| Phase 4 has a mid-phase review after P4.6 | It is the largest phase |

---

## Phase 1: Foundation

### P1.1 Repository and local stack
Remove the browser demo (D-09) and create the layout in ARCHITECTURE §3.
- **Accept:** one command starts API, content gateway, worker, web, PostgreSQL with pgvector, S3, Mailpit and Keycloak; images are pinned; containers run as non-root; `.env.example` has no usable secret.
- **Test:** start from empty volumes in CI; health checks pass.

### P1.2 Fail-closed configuration
- **Accept:** production refuses to start for each missing, short, known or reused secret, for HTTP origins, and for matching app and content hosts; the error names the variable and never prints its value; no code derives a secret.
- **Test:** one case per rule; the production image has no seed module.

### P1.3 Database, migrations and RLS
- **Accept:** roles from ARCHITECTURE §4; first migration; tenant hook on every transaction; forced RLS everywhere except the documented list; composite foreign keys.
- **Test:** a catalogue test fails on any unprotected table; two-tenant select, insert, update, delete and foreign-key attempts; tenant is cleared on pooled connections and after rollback; unset tenant returns nothing.

### P1.4 Identity, sessions and MFA
- **Accept:** SECURITY §5 for passwords, access and refresh tokens, device list, revocation, optional single session, TOTP and recovery codes; workers can sign in without email.
- **Test:** refresh reuse ends the family; two tabs refresh safely; revoked access token fails on the next request; TOTP replay fails; wrong `Origin` fails.

### P1.5 Capabilities, tenants and staff access
- **Accept:** roles in PRD §8; every route declares a capability; staff need an assignment; client roles cannot be given to the wrong kind of organisation; the last admin cannot be removed; a user marked under 18 cannot be activated (D-12).
- **Test:** route scan fails on an undeclared capability; full role-by-route matrix; unassigned staff get 404.

### P1.6 Audit chain
- **Accept:** ARCHITECTURE §12; hourly checkpoints; `app.cli audit-verify`; allowed fields for `details`.
- **Test:** concurrent writers make one unbroken chain; edited, removed, reordered and truncated entries are detected; the runtime role cannot update or delete.

### P1.7 Storage, worker and mail
- **Accept:** job commits with the state change; retries, failed list and heartbeat; presigned multipart upload with quarantine; mail through the worker; queue library confirmed or fallback chosen and recorded in `docs/adr/`.
- **Test:** rollback leaves no job; a killed worker's job runs again once; an upload with false size, hash or type is rejected; one tenant cannot use another's object key.

### P1.8 Rate limits, headers and errors
- **Accept:** SECURITY §5 limits and §6 headers; error responses have a stable code and correlation id and no internals.
- **Test:** limits hold with two API processes; header snapshots for both origins.

### P1.9 Web shell and design system
- **Accept:** sign-in, organisation switch, device list and user admin; tokens, form controls, table, dialog, hazard card; eight interface languages plus Arabic layout; tenant colour check.
- **Test:** component tests; axe, keyboard, RTL and 320 px on every screen; no token in `localStorage`.

### P1.10 CLI, seed and CI
- **Accept:** `create-tenant`, `create-admin`, `seed-demo` (Swift, the five fictional clients and the e-Governance portal); GitHub Actions for lint, types, tests, migrations, web, images and scans.
- **Test:** seed runs twice without duplicates; seed refuses in production; CI passes on a clean checkout.

**Phase result:** a person can sign in, work in the right tenant and nowhere else, and every action is recorded.

---

## Phase 2: Swift Knowledge core

### P2.1 Guides, versions and contracts
- **Accept:** guide, version, block, variant and approval model; C1–C5 v1.0 schemas; published content protected by trigger; prototype fixtures converted.
- **Test:** schema snapshots; direct SQL update of a published version fails; every outcome rule in PRD §6.

### P2.2 Source intake and OCR
- **Accept:** Markdown, TXT, DOCX, PPTX, PDF and image upload; OCR for the languages in PRD §10; page positions kept; new revision supersedes the old one and flags affected guides; low-confidence pages highlighted.
- **Test:** hostile file fixtures; scanned page in each OCR language; duplicate file returns 409.

### P2.3 Extraction with citations
- **Accept:** heuristic extractor and optional Ollama adapter; strict schema; every block cites a page and excerpt; injection findings shown; provenance stored.
- **Test:** invented excerpt is rejected; injection corpus changes no state and calls no tool; model outage falls back or fails clearly.

### P2.4 Split-screen reviewer
- **Accept:** source highlight next to blocks; edit, reorder and retype; provenance badges; comments; `row_version` conflicts show both edits.
- **Test:** E2E review by keyboard; conflicting edits return 409 and lose nothing.

### P2.5 Risk-tiered lifecycle
- **Accept:** all of PRD §5, including hazard floor, unchanged-hazard rule, language qualification and minor-revision checks.
- **Test:** table-driven tests for each tier, role and state; self-approval fails through the API and in SQL; changing one digit cannot be "minor".

### P2.6 Diff, blast radius and withdrawal
- **Accept:** block-level visual diff in every language; affected languages, media, courses, packages and hosts listed before confirming; withdrawal needs a reason and stops answers at commit.
- **Test:** a request after commit gets `WITHDRAWN`; dependent media and packages are marked; restricted objects are not revealed.

### P2.7 Translation and hazard check
- **Accept:** block-aligned translation; codes, numbers and units protected; bilingual and hazard sign-off per language; RTL preview; "needs native review" label.
- **Test:** altered unit blocks approval; translator cannot approve; Arabic with embedded codes displays correctly.

### P2.8 Media and narration
- **Accept:** PPTX slides from a client template; scripts; audio upload with listening check; annotated diagrams; rights id required; `stale` and `minor_revision_pending` separate.
- **Test:** content change removes media from delivery; minor change does not; expired rights block approval; slides open and contain every hazard block.

**Phase result:** a client manual becomes an approved, multilingual guide with a full record of who approved what.

---

## Phase 3: Hybrid delivery, benchmarks and hosts

### P3.1 Deterministic resolve
- **Accept:** context-key path of ARCHITECTURE §8; all reason codes; C5 event for each request.
- **Test:** contract tests; restricted, other-tenant, future, expired and withdrawn versions never appear, in content or in the reply's shape.

### P3.2 Search
- **Accept:** BM25 with term statistics; romanised matching; exact codes; optional embeddings; calibrated thresholds.
- **Test:** native, code-mixed, romanised, misspelt and no-answer queries; lexical search still works with embeddings off or down.

### P3.3 Benchmark gate
- **Accept:** B1, B2 and B4 with the gates in PRD §9; report by language with sample size; gold set at ≥ 200 queries, marked synthetic until SMEs confirm it.
- **Test:** CI fails on a missing or null threshold, on a seeded regression and on any leak.

### P3.4 Field guide lookup
- **Accept:** a guide in three taps by task, situation or equipment; language switch; clear abstention with next step and escalation; outdoor mode; unanswered need recorded.
- **Test:** E2E on a small phone; axe; screen-reader names on hazard cards; no silent language change.

### P3.5 Model A packages
- **Accept:** general content only; Ed25519 signature; `expires_at`; deployment status `current`, `stale`, `withdrawn_content`; reference verifier.
- **Test:** changed byte, unknown key, expiry and restricted text are all refused; key rotation keeps old packages valid until expiry.

### P3.6 Model B host API
- **Accept:** SECURITY T9; keys shown once; instant disable and rotation; sealed signing secrets.
- **Test:** replay under concurrency, long claim, wrong issuer, wrong algorithm and old key all fail.

### P3.7 Demo hosts
- **Accept:** `hosts/bank` and `hosts/portal` work with Models A and B; the browser never receives a host secret.
- **Test:** E2E for both hosts in both modes, including withdrawal and expiry.

**Phase result:** approved guidance reaches workers and client applications, with measured retrieval quality.

---

## Phase 4: Swift Learn

### P4.1 Courses and tracks
- **Accept:** versioned courses, ordered steps, catalogue, private and cohort courses, the four solution tracks, guide links in both directions.
- **Test:** people in progress keep their version; withdrawn guide disappears from the step.

### P4.2 Content gateway and packages
- **Accept:** ARCHITECTURE §7; SCORM 1.2, SCORM 2004 data model, xAPI, cmi5; multi-SCO; warnings for unsupported sequencing.
- **Test:** hostile package cannot read the app, the API or another package; launch code works once; sample packages from the target authoring tools where Swift can supply them.

### P4.3 Tracking and plausibility
- **Accept:** attempts, resume, best score; flags for T11; staff previews excluded.
- **Test:** duplicate and out-of-order commits; reopening does not undo completion; each flag rule.

### P4.4 Lessons, quizzes and assignments
- **Accept:** question banks, random order, attempt limits, feedback; accessible lesson player; interactive video questions; rubric grading.
- **Test:** answers never reach the browser before submission; the server decides scores; an instructor sees only their learners.

### P4.5 Video
- **Accept:** HLS ladder, thumbnails, captions, transcript search, optional watermark, one active stream, metered minutes.
- **Test:** expired segment URL fails; second stream ends the first; portrait and low-resolution sources; caption errors reported.

### P4.6 Enrolment and automation
- **Accept:** groups, paths, prerequisites, standing rules by role, department, location and hire date; CSV import with dry run; reminders in tenant time.
- **Test:** cycles rejected; rules run twice without duplicates; daylight-saving changes; import errors by row.

**Mid-phase review.**

### P4.7 ILT and VILT
- **Accept:** sessions, capacity, waitlist, meeting link, rotating QR check-in, roster, feedback, blended completion.
- **Test:** last seat under concurrency; old or shared QR code refused; manual correction is audited.

### P4.8 Certificates and skills
- **Accept:** gap-free numbers, validity, renewal, revocation, white label, public verification, skills matrix.
- **Test:** 100 concurrent issues give 100 sequential numbers; public page shows minimum data and lapsed or revoked state.

### P4.9 Engagement
- **Accept:** badges, streaks, XP, opt-in team leaderboard, microlearning feed, moderated Q&A.
- **Test:** off by default; minors never appear; small teams suppressed.

### P4.10 SSO and SCIM
- **Accept:** SECURITY §5; tested with Keycloak; SCIM users and groups.
- **Test:** state, nonce, issuer, audience, domain and clock cases; private address blocked; deprovisioning ends sessions.

### P4.11 LTI 1.3 and webhooks
- **Accept:** launch, deep linking, names and roles, grade return; signed webhooks with retry; adapter interface for chat tools.
- **Test:** forged or replayed launch fails; run against a real Moodle; webhook to a private address refused.

### P4.12 White label
- **Accept:** logo, palette, sender name, subdomain, portal copy by language.
- **Test:** low-contrast colour refused; one tenant's branding never appears in another; hazard colours cannot be changed.

**Phase result:** a client can run onboarding, compliance and blended training under its own brand.

---

## Phase 5: Swift Studio

### P5.1 Intake
- **Accept:** training needs wizard with saved drafts; creates project code, scope, stages and tasks.
- **Test:** interrupted wizard resumes; each authoring tool and format gives the right template.

### P5.2 Production board
- **Accept:** configurable stages, tasks, owners, SLA dates, rounds; working calendar for each project; list view as an accessible alternative to dragging.
- **Test:** gates cannot be skipped; holidays and timezones; keyboard-only use.

### P5.3 Client review portal
- **Accept:** pins on storyboard, PDF, slide, video time and live build; categories, owners, states; rounds; sign-off tied to the build hash.
- **Test:** client reviewer cannot see internal notes or edit; a new build needs new sign-off; pins survive resizing.

### P5.4 Change requests
- **Accept:** in-scope or billable, estimate, client approval, effect on dates; retainer hours.
- **Test:** billable work cannot start before approval; full history.

### P5.5 ILT-to-digital workbench
- **Accept:** objectives, gaps, modules, storyboard and quiz drafts with citations; accept, edit or reject each item; export to a course or guide draft.
- **Test:** uncited items cannot be submitted; nothing publishes automatically; large deck handled by the worker.

### P5.6 Localisation hub
- **Accept:** string tables, XLIFF and CSV, locked glossary, cultural checklist, voice-over queue, subtitles, five statuses.
- **Test:** XLIFF round trip without loss; changed source marks strings outdated; glossary violations block approval; listening check covers codes, units and hazards.

### P5.7 Assets and rights
- **Accept:** brand kits, templates, characters, licences, voice releases; usage found automatically; expiry alerts.
- **Test:** expiring licence lists every affected course and guide; expired asset blocks publishing.

### P5.8 Release gate
- **Accept:** checklist by deliverable type with evidence; automatic checks where possible; publishing blocked until signed off.
- **Test:** producer cannot sign off their own build; a changed build clears sign-off.

**Phase result:** Swift can run a client project from intake to gold without spreadsheets or email threads.

---

## Phase 6: Impact, Trust & Ops, offline and release quality

### P6.1 Practice and readiness
- **Accept:** branching scenarios in assisted and independent modes; scoring explained with links to blocks; readiness states.
- **Test:** same choices always give the same score; withdrawn guide changes readiness.

### P6.2 L1–L4 analytics
- **Accept:** surveys, pre/post results, item analysis, course-to-guide transfer, observation checklists, KPI import, stuck learners, unanswered needs.
- **Test:** totals reconcile with source events; small groups suppressed, including by subtraction; definitions shown next to figures.

### P6.3 QBR and exports
- **Accept:** one-click PDF with method, sample size and limits; safe CSV; scheduled reports.
- **Test:** figures match the screen; tagged, readable PDF in Indic and Arabic text; formula cases.

### P6.4 Privacy centre
- **Accept:** SECURITY §8: access, erasure, consent, minors, retention with dry run, legal hold.
- **Test:** erased person is absent from tables, storage, search and exports while the audit chain verifies; restored backup is erased again; minor accounts produce no behavioural data.

### P6.5 Grievance tracker
- **Accept:** public and signed-in intake; 72 h and 30 day clocks; warnings; escalation; resolution record.
- **Test:** boundary times by clock control; automatic receipt does not stop the clock; waiting does not pause it.

### P6.6 Portfolio, usage and retainers
- **Accept:** cross-tenant aggregates; seats, storage, minutes, AI credits, languages, hours; thresholds; CSV and JSON invoice export.
- **Test:** the portfolio role cannot read base tables; usage reconciles; no learner names appear.

### P6.7 Offline field app
- **Accept:** ARCHITECTURE §10 and D-06.
- **Test:** withdrawn guide purged before new content; clock turned back; storage deleted; interrupted sync; logout removes data; tested on a real low-cost Android phone. **The phone test is open; Phase 6 was approved with it on 2026-12-24.**

### P6.8 Observability
- **Accept:** traces, metrics, Sentry with scrubbing, dashboards, alerts and runbooks.
- **Test:** correlation id follows request to job; planted personal data does not reach logs or Sentry.

### P6.9 Release quality
- **Accept:** complete E2E for each role; security regression suite; load test at PRD §9 targets; restore and key-rotation rehearsal; 90 days of demo history; deployment guide.
- **Test:** full CI, the go-live list in SECURITY §11, and a clean install by following the guide.

**Phase result:** Swift can show a client what training changed, meet its privacy duties and operate the service.

---

## Phase 7: Client lifecycle

From Swift's KMS blueprint. The comparison, the rules and the decisions are in [CLIENT_LIFECYCLE.md](CLIENT_LIFECYCLE.md).

### P7.1 Task tracking
- **Accept:** reviewer, priority, start, hours, progress and state; one status label by fixed order; my tasks and workload; alerts to owner and manager.
- **Test:** the owner cannot approve; the constraint refuses it too; label at each boundary, weekend and holiday; alerts go out once.

### P7.2 Enquiry and NDA
- **Accept:** sales registers an enquiry in Swift's own organisation; it becomes a client only when an admin approves it. NDA from a
  versioned template, signed by one named person on each side with a second factor, kept with its hash. Second factor for all
  Swift staff and client administrators after a notice period (D-19).
- **Test:** no second person, no approval, in the service and in SQL; changed text, wrong hash, missing authenticator, old sign-in and
  the sender are refused; the runtime role cannot change a signed text; nothing is visible to another client; the notice date does not move.

### P7.3 Quotation and purchase order

Built. Rules: [CLIENT_LIFECYCLE.md](CLIENT_LIFECYCLE.md) §5. Accept: sums exact to the paisa; numbered and immutable once sent, also for
the database role; the client answers what it read; finance compares the order and never checks its own offer; no price leaves
its client.

### P7.4 Start gate

Built. Rules: [CLIENT_LIFECYCLE.md](CLIENT_LIFECYCLE.md) §6. Accept: a new project stays in its first stage without a signed NDA and
a checked order of the same client; an admin's exception needs a reason and is audited; older projects go on.

## Phase 8: Invoices, maintenance, defects and working together

### P8.1 Invoices

Built. Rules: [CLIENT_LIFECYCLE.md](CLIENT_LIFECYCLE.md) §7. Accept: no invoice before finance filled in the settings and a second person
approved them; tax by state, exact to the paisa; numbers without gaps across clients, under load, after a rollback and over 1 April;
immutable for the database role too; payments and TDS never exceed the invoice; ageing at its edges; a client sees only its own.

### P8.2 Maintenance and tickets

Built. Rules: [CLIENT_LIFECYCLE.md](CLIENT_LIFECYCLE.md) §8. Accept: maintenance starts when the warranty ends, and only the client orders
it; reminders at 60, 30 and 7 days, once each; the platform compares a ticket with the plan and nobody overrules it; hours stay exact when two
people estimate at once; work outside the plan becomes a billable change request, work inside it cannot; without cover a danger can still be
reported and guides go on working; notes never reach the client.

### P8.3 Test runs and defects

Built. Rules: [CLIENT_LIFECYCLE.md](CLIENT_LIFECYCLE.md) §9. Accept: a run covers every test case on the newest build and never changes
afterwards; a failure brings a defect with a severity and pictures; a defect becomes a task; only QA closes it, on a newer build, and never the
person who fixed it or worked on that build; no build is released, moved on or published with a critical or major defect that is not closed;
an application is reviewed at a test address that carries no password or token; clients never see tests or defects.

### P8.4 Working together

Built. Rules: [CLIENT_LIFECYCLE.md](CLIENT_LIFECYCLE.md) §10. Accept: a message for the team never reaches the client, and its mail never contains
the text; meeting notes stay as the client read them; a task waits for the tasks before it, and never in a circle; the timeline also exists as a
table; files on tasks are only downloaded; people write only their own hours, and closed hours never change; a second person checks a lesson before
it leaves the client, and the platform refuses one that names the client; the search never reads the work of another client.

---

## Inputs needed from Swift

| Needed | For | By |
|---|---|---|
| Decisions D-01 to D-12 | Everything | Start of Phase 1 |
| Real SME gold answers and native-speaker queries | P3.3 | Phase 3 |
| Sample SCORM, xAPI and cmi5 exports from each authoring tool | P4.2 | Phase 4 |
| Real, cleared PPTX, manuals and scans | P2.2, P5.5 | Phase 2 |
| Legal review of SECURITY §8, and the name of the Grievance Officer | P6.4, P6.5 | Before Phase 6 |
| Production domain, wildcard certificate, hosting account | P4.2, P6.9 | Phase 4 |
