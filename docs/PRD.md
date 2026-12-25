# Swift Platform v2: product requirements

Status: **approved**; additions since phase 6 are in [CLIENT_LIFECYCLE.md](CLIENT_LIFECYCLE.md) · Owner: Swift Solution Pvt Ltd · Decisions needed: [§13](#13-decisions-to-approve)

## 1. Purpose

Swift builds training for client organisations: 25+ years, 1,000+ projects, 200+ clients (company
figures). Today a project's intake, review rounds, translations, delivery and results sit in separate
tools. After a course ends, neither Swift nor the client can easily see whether people use what they
learned.

Swift Platform puts that whole path in one product:

> intake → production → client sign-off → course → approved guidance at work → evidence of impact

What sets it apart is the link between a course and the approved guide a worker opens on the job. It
helps the worker at the moment of need, and it gives Swift evidence of transfer to show a client.

## 2. Users and what they need

| User | Needs | Main screens |
|---|---|---|
| Frontline worker | The right approved step, in their language, on a cheap phone with poor signal | `/field` |
| Manager | Who is stuck, observation checklists, session approvals | Team |
| Client admin, learning lead | Enrol people, prove compliance, manage branding | Learn console |
| Client reviewer | Comment on a draft and sign off without spreadsheets | Review portal |
| Instructor | Roster, attendance, grading | Sessions |
| Swift project manager | Milestones, change requests, SLA clocks | Studio board |
| Swift instructional designer | Turn PPTX, PDF and manuals into a storyboard with citations | Workbench |
| SME, bilingual, hazard reviewers | Compare source and draft, see what changed, decide | Split-screen reviewer |
| Swift leadership, client sponsor | Training results next to business KPIs | Impact, portfolio |

## 3. Services mapped to modules

| Swift service | Module |
|---|---|
| Rapid e-learning and outsourcing (48 h discovery, 3–5 day prototype) | Studio intake, stage board, package import |
| ILT/VILT to e-learning conversion | Studio workbench |
| Custom, video and gamified learning | Studio, Learn, practice scenarios |
| Localisation and cultural adaptation | Studio localisation hub |
| Onboarding, compliance, sales enablement, university courseware | Learn solution tracks |
| LMS implementation and consultancy | Learn white-label, SSO, SCIM, LTI |
| Privacy commitments | Trust & Ops |

## 4. Product principles

1. **Approved content only at runtime.** AI helps only while authoring and always produces an editable draft.
2. **Separation of duties.** No one approves their own work.
3. **Governance matches risk**, so routine content is not stuck behind safety review.
4. **Published versions never change**, and withdrawal takes effect at once wherever Swift controls delivery.
5. **Honest abstention.** No approved answer means the system says so, with a reason code.
6. **Two independent tenant barriers:** application queries and PostgreSQL RLS.
7. **Tamper-evident audit** that still verifies after a person's data is erased.

## 5. Risk-tiered governance

### Approval path

| Risk | Typical content | Source language | Each translation |
|---|---|---|---|
| `HIGH` | Safety, EHS, banking, regulatory | author → SME → hazard reviewer | translator → bilingual reviewer → hazard reviewer |
| `MEDIUM` | Operational procedures | author → SME; hazard reviewer if hazard blocks changed | translator → bilingual reviewer; hazard reviewer if hazard blocks changed |
| `LOW` | Routine retail and office how-tos | author → SME | translator → one approver qualified in that language |

Rules that apply at every level:

- **Hazard floor.** An object with a `warning`, `prohibition` or `escalation` block cannot be `LOW`. The
  system raises it to `MEDIUM`. Otherwise the LOW path would let hazard text skip its independent check.
- **"Hazard blocks changed"** means the content hash of any hazard block, or their order or number,
  differs from the last hazard-checked version in that language. A first version always counts as changed.
- **Lowering risk** needs an SME who is not the author, plus a written reason. Both are audited.
- **Language qualification** is recorded per person (`user_languages`). A role alone is not enough.
- The prototype did not independently hazard-check source-language text. v2 does.

### Version lifecycle

`draft → in_review → published → superseded | withdrawn | suspended`; a reviewer can return a version
from `in_review` to `draft` with a reason. Translations have their own state: `not_started`, `draft`, `bilingual_review`,
`hazard_check`, `approved`, `withdrawn`.

### Minor revisions

A minor revision marks linked media `minor_revision_pending`. Existing audio stays playable, and the
media producer decides whether to re-record. Any other change marks media `stale`, which removes it from
delivery. The author proposes "minor" and the SME confirms it. The system refuses the label if a hazard
block, number, unit, code or name of equipment changed, or if a block was added, removed or reordered.

### Withdrawal

| Where | Effect |
|---|---|
| Live app and Model B | Stops with the committing transaction |
| `/field` offline copy | Purged at next connection; locked when its offline limit passes ([D-06](#13-decisions-to-approve)) |
| Linked media | Marked `stale`, not served |
| Model A package | Flagged `withdrawn_content`; stops at `expires_at` **if the host honours the check** |

Swift cannot remotely delete content from a device that never reconnects or from a client's own host
application. Contracts and training material should say so.

## 6. Knowledge contracts C1–C5 v1.0

The prototype's contracts are version `0.1-demo` and describe themselves as provisional; there is no v1.0
to carry over. This section proposes v1.0. **Approval of this document freezes it.** The prototype has
no known production hosts, so v2 does not accept `0.1-demo` requests.

| Contract | Purpose | Change from `0.1-demo` |
|---|---|---|
| **C1** Context request | tenant, request id, language, host app and version; optional task, workflow state, screen, asset, equipment model, zone, situation, free-text query | `contract_version` is `"1.0"` |
| **C2** Knowledge response | outcome, exact object version, blocks, citation, media, escalation route | `reason` becomes the closed list below; adds optional `reason_detail` and `available_languages` |
| **C3** Version reference | version, source hash and spans, approval state, supersession, withdrawal | `approver` is a pseudonymous `actor_ref` |
| **C4** Media reference | media id, object version hash, rights id, approval state, URI | `rendition_uri` is short-lived; adds `expires_at` |
| **C5** Analytics event | event, pseudonymous actor, exact object version, outcome, channel | `schema_version` is `"1.0"` |

Endpoints: `POST /api/knowledge/resolve` (signed-in users) and `POST /api/host/knowledge` (Model B hosts).
Unknown fields are rejected. The user's role comes from the verified identity, never from the body.

**Outcomes:** `answer`, `need_context`, `abstain`, `not_permitted`. Only `answer` may carry object fields.
`need_context` must list `required_context`.

| `reason` | Outcome | Replaces (`0.1-demo`) |
|---|---|---|
| `NO_APPROVED_MATCH` | `abstain` | `no_applicable_object`, `no_confident_match`, `situation_not_covered` |
| `LANGUAGE_NOT_APPROVED` | `abstain` | `language_not_approved` |
| `WITHDRAWN` | `abstain` | new |
| `AMBIGUOUS_CONTEXT` | `need_context` | `missing_task`, `missing_context`, `ambiguous_match`, `several_objects_apply` |
| `RESTRICTED_ROLE` | `not_permitted` | `role_not_permitted`, `tenant_mismatch` |

- `reason_detail` keeps the finer distinction. "This situation is not covered" is a more useful message to
  a worker than "no match", and it feeds the unanswered-need report.
- `WITHDRAWN` is returned only to someone whose role could have read the withdrawn guide. Everyone else
  gets the answer they would get if it never existed.
- `available_languages` lists approved languages for a guide the person may read. The worker chooses;
  the system never switches language by itself.

## 7. Functional scope

Acceptance criteria for each item are in [BACKLOG.md](BACKLOG.md).

### A. Swift Studio
- **Intake:** training needs analysis (goal, audience, devices, languages, authoring tool, format, launch
  date) that creates a project, scope and task template.
- **Production board:** Discovery 48 h → Content strategy → Storyboard → Prototype 3–5 d → Alpha → Beta client
  review → QA/WCAG audit → Gold → Published. Stages are configurable per template. Tracks rounds, due dates,
  in-scope and billable change requests, and versioned sign-off.
- **Task tracking:** owner, reviewer, priority, dates, hours and progress, one status label, my tasks, workload and
  alerts ([rules](CLIENT_LIFECYCLE.md#3-p71-task-tracking-built)).
- **Client review portal:** comments pinned to a slide, screen or video time; category; owner;
  `open → resolved → verified`; milestone sign-off tied to the exact build reviewed.
- **Conversion workbench:** PPTX, DOCX, PDF, scans and transcripts become draft objectives, gaps, modules,
  storyboard, quiz bank and guide blocks. Every item cites `source_page` and `excerpt_text`.
- **Localisation hub:** single-source string tables, XLIFF and CSV round trip, locked glossary, cultural
  checklist, voice-over queue with listening check, VTT/SRT subtitles.
- **Asset and rights registry:** templates, brand kits, characters, voice releases, licences; expiry alerts
  list every affected course and guide.
- **Release gate:** tracking, responsive, WCAG 2.2 AA, caption and RTL checks. Nothing publishes until it is signed off.

### B. Swift Learn
- **Course steps:** SCORM 1.2 and 2004, xAPI, cmi5, native lesson, native quiz, interactive video, hosted
  video, external link, graded assignment.
- **Solution tracks:** onboarding, recurring compliance, sales enablement, university courseware.
- **Video:** HLS (360p–1080p), captions, transcript search, optional moving watermark, single active stream.
- **ILT/VILT:** sessions, capacity, waitlist, QR attendance, roster, feedback, blended completion rules.
- **Automation:** groups, paths, prerequisites without cycles, standing enrolment rules, reminders in the tenant's timezone.
- **Engagement (opt-in):** badges, streaks, XP, team leaderboards, microlearning feed, moderated Q&A. Off for minors.
- **Skills and certificates:** competency matrix, numbered certificates, renewal, public `/verify/:code`.
- **Interoperability:** SCIM 2.0, LTI 1.3 (Swift as the **tool** inside a client's LMS), OIDC SSO, signed webhooks.
- **White label:** logo, contrast-checked palette, sender name, subdomain, localised portal copy.

### C. Swift Knowledge
- Governed resolve API, bidirectional course–guide links, guide lookup by task, situation or equipment.
- **Model A:** signed, general-distribution export with `expires_at`. **Model B:** live host API.
- Slides, narration and annotated diagrams tied to the exact version they were made from.
- Benchmark suite with pass/fail gates (§9).

### D. Practice and Swift Impact
- Branching scenarios with explainable, rule-based scoring that cites approved blocks.
- Programme readiness: `ready`, `partial`, `gap`.
- L1 reaction, L2 learning, L3 behaviour, L4 results; who is stuck; unanswered needs; QBR PDF; CSV export.
- **Claims stay honest.** L3 and L4 views show association over time, not proof of cause. The QBR states
  sample size and method, and hides groups smaller than `SCK_MIN_CELL_SIZE` (default 5).

### E. Swift Trust & Ops
- Portfolio console, retention engine, data-subject requests, consent records, grievance tracker, usage
  metering with thresholds and invoice export, health and observability.

## 8. Roles and capabilities

Routes check capabilities. Roles are only bundles of them. Everyone has `knowledge.query`, `practice.attempt` and `course.learn`.

| Role | Capabilities (beyond baseline) |
|---|---|
| **Swift staff** | |
| `admin` | `org.manage`, `user.manage`, `host.manage`, `audit.view`, `portfolio.view`, `privacy.manage`, `retention.manage`, `usage.view`, `package.export`, `nda.approve`, `nda.sign`, `start.waive`, `billing.approve` |
| `sales` | `enquiry.manage`, `nda.manage`, `quote.manage` |
| `finance` | `order.verify`, `invoice.manage` |
| `project_manager` | `project.manage`, `milestone.manage`, `change_request.manage`, `review.moderate`, `usage.view`, `portfolio.view`, `ticket.manage` |
| `instructional_designer` | `source.upload`, `draft.edit`, `storyboard.edit`, `language.draft`, `scenario.manage`, `course.manage` |
| `qa_reviewer` | `qa.signoff`, `knowledge.read` |
| `sme` | `version.review`, `draft.edit`, `media.approve`, `package.export`, `audit.view` |
| `bilingual_reviewer` | `language.draft`, `language.approve` |
| `hazard_reviewer` | `hazard.check` |
| `media_producer` | `media.produce`, `asset.manage`, `rights.manage` |
| `analyst` | `analytics.view`, `portfolio.view`, `report.export` |
| **Client staff** (own organisation only) | |
| `client_admin` | `user.manage`, `course.manage`, `enrolment.manage`, `branding.manage`, `sso.manage`, `analytics.view`, `audit.view`, `package.download`, `privacy.request`, `nda.sign`, `quote.accept`, `order.place`, `invoice.view`, `ticket.raise` |
| `learning_lead` | `course.manage`, `enrolment.manage`, `session.manage`, `analytics.view`, `report.export`, `ticket.raise` |
| `manager` | `team.view`, `observation.record`, `session.approve`, `learner.nudge` (own team only) |
| `client_reviewer` | `review.comment`, `milestone.signoff` |
| `instructor` | `session.run`, `attendance.record`, `assignment.grade` (own sessions only) |
| `worker` | baseline |

- No role holds both sides of an approval by default. If a person has both roles, the per-item check still stops self-approval.
- Swift staff work in one client at a time and only in clients they are assigned to. Entering a client is audited.
- Admin rights do not include content approval.

## 9. Quality targets

These are **proposed**, not measured. The prototype's gold set has about 14 synthetic queries and its
recall and latency thresholds were never set, so its perfect scores say little.

| Benchmark | Metric | Gate |
|---|---|---|
| B1 extraction | step recall | ≥ 0.95 |
| | hazard-block recall | 1.00 |
| | invented blocks | 0 |
| B2 retrieval | precision of answers given | ≥ 0.97 |
| | recall@1 on answerable queries | ≥ 0.90 |
| | hazard-block recall in answers | 1.00 |
| | false-abstention rate | ≤ 0.10 |
| | correct abstention | ≥ 0.95 |
| | wrong-version, wrong-tenant or restricted leakage | 0 |
| B4 runtime | answers without generative inference | 1.00 |
| | resolve p95 on the CI runner | ≤ 300 ms |

- The gold set grows to at least 200 queries, with at least 20 per supported language, before these gates
  support any claim to a client. Results are reported per language with sample size.
- Thresholds are set before a run and never relaxed to match a result.
- B3 (GPU model serving) is out of scope because runtime answers use no generative model.

**Service targets (planning assumptions):** 50 tenants, 50,000 learners, 2,000 concurrent users; API p95
≤ 500 ms; 99.5% monthly availability; recovery point ≤ 15 min; recovery time ≤ 4 h.

## 10. Languages

| Scope | Languages |
|---|---|
| Interface and content | `en, kn, ta, te, hi, ml, mr, bn` |
| Optional content | `ar` (RTL), `fr`, `es`, `de` |
| OCR | `en, kn, hi, ta, te` at launch. Scans in `ml`, `mr`, `bn`, `ar` need typed text or [D-10](#13-decisions-to-approve) |

Synthetic translations in the repository are drafts. Each stays labelled "needs native review" until a
qualified person approves it.

## 11. Privacy commitments

Retention defaults (client data: active + 7 years; prospects: 3 years; financial: 7 years; analytics:
2 years) and the grievance clocks (acknowledge in 72 h, resolve in 30 days) come from the project brief. **The published policy page
could not be reached while writing this, so compare it with this section before launch.** Design is in
[SECURITY.md §8](SECURITY.md#8-privacy-and-data-protection).

## 12. Not in scope

- Studio-grade DRM. HLS with a watermark discourages copying; it cannot stop screen recording. Widevine L3 on
  budget Android phones is software-only, so buying DRM would not close that gap on the target devices.
- Full SCORM 2004 sequencing and navigation. v2 supports the data model and simple prerequisite order, and
  import warns when a manifest relies on more.
- LTI platform role (launching other vendors' tools), payment processing, payroll or HRIS, native app-store apps.
- Editing Articulate, Captivate, Lectora, iSpring or Elucidat source files. Published packages are imported.
- WhatsApp, Slack and Teams delivery: v2 ships the webhook adapter interface, not certified integrations.
- Machine translation at runtime, chat with an LLM, automated grading by an LLM.
- Formal certification (SCORM/cmi5/LTI conformance, ISO 27001, SOC 2). The design should not block it later.

## 13. Decisions to approve

Each has a default. Approving this pack accepts the defaults unless you change them.

| ID | Question | Default in this pack | Why it matters |
|---|---|---|---|
| **D-01** | Are the v1.0 contract changes in §6 right? | Yes, then frozen | Hosts build against them |
| **D-02** | Can a client's own expert approve content? | Yes: `sme`, `bilingual_reviewer` and `hazard_reviewer` can be granted to client users, in their own organisation only | The brief lists these as Swift roles, but for HIGH-risk procedures the client usually owns the authority to approve |
| **D-03** | May LOW content skip bilingual review? | It needs one approver qualified in the language; hazard content is never LOW | Read literally, the brief publishes LOW translations that nobody who reads the language approved |
| **D-04** | Is data residency enforced or only labelled? | Enforced: one deployment per region, and a production deployment refuses tenants from another region | A `me-central-1` label on data stored in Mumbai is not residency |
| **D-05** | Which S3-compatible server for local development? | **Changed in phase 1 and approved there:** SeaweedFS for local and CI only; managed S3 or R2 in production. The approved default was a maintained MinIO image | MinIO stopped publishing community images in October 2025 and its repository is in maintenance mode. See [ADR 0002](adr/0002-local-object-storage.md) |
| **D-06** | How long may a guide be used offline? | HIGH 72 h, MEDIUM 7 days, LOW 14 days; then locked with the escalation contact shown. Restricted guides are never stored offline | Without a limit, a phone that stays offline shows withdrawn safety steps forever |
| **D-07** | Benchmark gates in §9? | As listed | They block releases |
| **D-08** | Which AI may process client documents? | Deterministic extractor by default, local Ollama optional; hosted models off until a client opts in by contract | Client manuals may be confidential, and hosted models may move data out of region |
| **D-09** | Replace the existing code? | Yes: P1.1 removes the browser demo from this branch. Git history, `main` and `platform` keep it | "Rewrap existing code" was read as permission to rewrite |
| **D-10** | Add OCR for `ml`, `mr`, `bn`, `ar`? | No, as in the brief | These are supported content languages, so scans need manual typing |
| **D-11** | May the phase order change slightly? | Yes, see [BACKLOG.md](BACKLOG.md#changes-from-the-brief) | Some Phase 6 items are needed in Phase 1 |
| **D-12** | Can minors use the platform before consent flows exist? | Yes, since P6.4: an account opens only once an admin records a parent's verified consent. How to verify a parent still needs a legal decision | Avoids processing children's data without verified consent |
| **D-13** | What does an "invoice export" hold? | Quantities, what the plan includes and what is above it, as CSV and JSON. No prices, taxes or invoice numbers; the accounting system adds them. A plan that runs out warns Swift and never stops a worker or learner | The brief gives no prices or tax rules, and stopping safety guidance over a bill would be dangerous. D-14 replaces the part about prices for Swift's own contracts |
| **D-14** to **D-19** | Prices, who uses the management side, signing, taxes, accounting, second factor | Approved on 25 December 2026. See [CLIENT_LIFECYCLE.md](CLIENT_LIFECYCLE.md#10-decisions-approved-as-proposed) | They open phases 7 and 8 |
