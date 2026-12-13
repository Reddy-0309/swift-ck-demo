# Architecture

## Shape

One FastAPI service owns all state in PostgreSQL. The React app is static and talks only to
`/api`. In the container image the API also serves the built web app; on Vercel the web app is
static and `/api` is rewritten to the hosted API.

```
 Field app (workers)   Console (Swift + client staff)    Host apps (rider app, branch tool, portal)
          \                    |                              |
           \_____ /api (JWT) __|            /api/hosts (API key + signed claim)
                         FastAPI
        ┌───────────────┼────────────────┐
  governance      delivery/resolve     analytics/packages
        └───────────────┬────────────────┘
                  PostgreSQL + file storage
```

## Tenancy

`tenant_id` (the organisation key) is on every table and in every query. Swift staff have home
organisation `swift` and select the working organisation with the `X-Org` header. Client staff and
workers are locked to their own organisation; a mismatched `X-Org` returns 403. Package, host,
programme and event data never cross organisations.

## Roles and capabilities

Roles map to capabilities (for example `version.review`, `language.approve`, `hazard.check`,
`programme.manage`, `analytics.view`). Endpoints check capabilities, not role names.

| Role | Purpose |
|---|---|
| admin | Platform administration |
| author | Uploads sources, drafts procedures and translations |
| sme | Reviews and approves a version; cannot approve their own draft |
| bilingual_reviewer | Approves a language variant |
| hazard_reviewer | Independent safety check of safety-critical wording |
| analyst | Read-only analytics |
| client_admin / learning_lead | A client's programmes, guides, hosts, insights |
| worker | Field app: ask, course, practice |

## Learning (LMS)

A **course** is an ordered list of **steps**: a hosted package (SCORM 1.2/2004, xAPI, cmi5), a native
lesson, a native quiz, or an external link/video. Steps can name the tasks whose approved guides they
teach (`task_ids`), which is how learning and on-the-job guidance stay connected: the learner sees the
guides beside the step, the field guide screen lists the learner's own steps for a task, and reports
show whether people who finished a course go on to use those guides.

- **Hosting.** A package is stored once, as the uploaded zip (database or file storage), and served file
  by file from a cached `ZipFile`. Uploads are checked for path traversal, file count and unpacked size;
  manifests are parsed with `defusedxml`.
- **Isolation.** Package content is served from `/api/lms/play/{token}/…` with a CSP `sandbox` (an
  opaque origin), so it cannot read the learner's session. It authenticates with a short-lived launch
  token (JWT, 8 h) in the URL. A small API shim injected into each HTML page provides the SCORM runtime
  (`API` and `API_1484_11`) and posts the data model to `…/__track`. xAPI and cmi5 content reports to
  `/api/lms/xapi/{token}/statements`; cmi5 also gets a `fetch` endpoint. Preflight requests from the
  opaque origin are answered by a middleware ahead of the site-wide CORS rules.
- **Tracking.** Results map to `not started / in progress / completed / passed / failed` per step; a
  course completes when every required step is done, which issues a certificate (numbered per
  organisation, with a public verification code). Reopening finished content never undoes a result.
- **Assignment.** Standing rules (everyone, or one job; optional due days) enrol current and future
  learners; people can also be enrolled by hand, or join open courses themselves. Overdue is computed
  from the due date. Staff previews are flagged and excluded from reports.
- **Large files.** Uploads go up in 3 MB pieces (`PUT` per piece, retried, then a finish call), up to
  200 MB, so they pass the 4.5 MB request cap on serverless hosting. Hosted video is served with HTTP
  `Range` requests. A multi-SCO SCORM package becomes one step per SCO.
- **Groups and paths.** Groups ("Store 14", "Night shift") hold people and can be an audience for a
  course. A learning path is an ordered list of courses; a course can also name prerequisites, and a
  blocked course says which course to finish first. Cycles are rejected.
- **Reminders.** Due-soon and overdue reminders and a weekly manager summary are written to an outbox
  (`LmsNotification`) and sent by `/api/jobs/run` (a daily Vercel Cron, or any scheduler; protected by
  `SCK_CRON_SECRET` / `CRON_SECRET` when set). Mail backend `outbox` records only; `smtp` sends and
  retries. No email leaves the system until SMTP is configured.
- **Certificates.** A course can set `valid_months`; expired certificates show as lapsed on the public
  verify page and the learner can renew (a new cycle). Brand colour and logo appear on the certificate.
- **Reports.** Per-question analysis, a "who is stuck" view (not started, idle, failing, overdue) and
  certificates due for renewal, each exportable as CSV.
- **People and sign-in.** CSV import (dry run, then apply; temporary passwords are shown once). OIDC
  single sign-on per organisation: authorization code with PKCE, client secret sealed with Fernet,
  just-in-time provisioning limited to allowed email domains. The redirect URI is built from
  `SCK_PUBLIC_URL` when set; set it to the web origin on hosts that proxy the API.
- **Branding.** Per-organisation colour (must reach 4.5:1 contrast against white) and logo (≤ 200 KB),
  applied to learner screens and certificates.
- **Schema on stateless hosts.** `core/schema_sync.py` adds missing tables and columns (additive only);
  `POST /api/admin/bootstrap` runs it. Alembic remains the source of truth for container deployments.
- **Accessibility.** `web/e2e/a11y.py` runs axe-core (WCAG 2.2 AA tags) over the main screens at 1400,
  390 and 320 px and fails on serious findings or sideways scrolling. It is a machine check; it does not
  replace screen-reader and real-device testing.

Capabilities: `lms.manage` (build, assign) and `lms.report` (results). Every learner endpoint is scoped
to the caller's organisation.

## Governance

Draft → review → publish. The approver must differ from the author. Published versions are
immutable; a change is a new version. Each language is approved separately, with a hazard check by
a different person. Withdrawing a version stops answers immediately, marks its media stale and
flags dependent package deployments as `withdrawn_content`. Every action is appended to an audit log.

## Delivery

`POST /api/knowledge/resolve` takes task, situation, equipment, language and role. It returns an
approved procedure exactly as published, a clarifying request, or an abstention with a reason; it
never improvises. Restricted-distribution content is served only to server-to-server hosts whose
signed claim vouches for the worker's role.

## Hosts

A host authenticates with an `sck_host_…` API key plus a short-lived HS256 `X-Host-Claim` signed
with its signing secret. Model A hosts install an exported general-only package and report their
installed version; Model B hosts call the live API.

## Extraction and drafting

Extractors are adapters: `heuristic` (default, deterministic), `ollama` (local LLM) and Tesseract
OCR for scans. Anything extracted is a draft that needs human review.

## Contracts

Host and event contracts are provisional (`0.1-demo`) and versioned in responses.
