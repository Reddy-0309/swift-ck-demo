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
