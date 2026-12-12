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
- **Limits.** Only the first SCO of a multi-SCO SCORM package is launched. Serverless hosting caps
  uploads at about 4.5 MB; the container deployment allows `SCK_MAX_UPLOAD_BYTES`.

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
