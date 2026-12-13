# Swift Knowledge — Contextual Knowledge, Experience & Analytics

A multi-tenant platform for **Swift Solutions**, an e-learning content company. Swift builds
courses for corporate clients, and this is the one place clients **host and run those courses**
(a learning management system) **and** get what learning alone can't give: **approved, role-aware
guidance at the moment of work**, kept consistent with the course content, available in eight
languages, and measured.

> All content, organisations and people are **synthetic**. Indic-language text is a
> demonstration draft that must be checked by a qualified native speaker before real use.

## What it does

| Area | Capability |
|---|---|
| Knowledge production | Upload a source (PDF, DOCX, scan), extract draft procedures, edit, submit for review, publish. No self-approval. Published versions are immutable. |
| Languages | Per-language translation, bilingual review and an independent hazard check before a language goes live. Eight languages. |
| Media | Slide decks and narration generated from approved wording; marked stale when the source changes or is withdrawn. |
| Learning (LMS) | Clients host courses here: SCORM 1.2 / 2004, xAPI and cmi5 packages run in the app and report progress; native lessons, quizzes, links and video; groups, learning paths and prerequisites; assignment rules with due dates; reminders; certificates with expiry and renewal; question-level and who-is-stuck reports. Each step links to the approved guides it teaches, and guides link back to the course. |
| Programmes | A client's course modules linked to guides. Readiness (ready / partial / gap) is computed from governed state. |
| Delivery | Worker field app: ask by task, situation and equipment; answers come only from approved content, or the app abstains. |
| Practice | Authors write decision scenarios (rules, guided and unseen questions); workers practise with hints and fixed, explainable scoring tied to the approved guide. |
| People & clients | Swift staff onboard client organisations, define their tasks, jobs, equipment and situations, and manage people. Client admins manage their own people. |
| Analytics | Unanswered-need gaps, usage by task, review time. Small counts are suppressed. |
| Packages & hosts | Model A: exported general-only package. Model B: live governed API with per-host keys and signed claims. Deployment status per host (current, stale, withdrawn content). |
| Sign-in & branding | Per-client OIDC single sign-on, CSV bulk import of learners, and client logo and colour on learner screens and certificates. The persona picker is demo-only. |
| Multi-tenancy | Every record is scoped to an organisation. Swift staff choose a working organisation; client staff and workers are locked to their own. |

## Layout

```
api/   FastAPI, SQLAlchemy 2, Alembic, PostgreSQL 16 (SQLite for quick local runs)
web/   React 18, TypeScript, Vite — the staff console and the worker field app
docker/, Dockerfile, docker-compose.yml   one image serves the API and the built web app
.github/workflows/ci.yml                  lint, tests on SQLite and PostgreSQL, migration check, image build
hosts/  two demonstration host apps (bank help panel, residence e-form) using the host API
docs/  architecture, runbook
```

## Run it locally

```bash
# API (SQLite, seeds synthetic data on first start)
cd api && pip install -e ".[dev]"
SCK_DEMO_LOGIN=true uvicorn app.main:app --port 8000

# Web (proxies /api to localhost:8000)
cd web && npm ci && npm run dev        # http://localhost:5173
```

Or everything with PostgreSQL:

```bash
export SCK_JWT_SECRET=$(openssl rand -hex 32)
docker compose up --build              # http://localhost:8000
```

Demo password for every account is `demo1234`. Useful accounts: `admin` (Swift admin),
`asha.author`, `vikram.sme`, `kavya.bilingual`, `ravi.hazard`, `nisha.analyst` (Swift staff);
`sunita.ops`, `neha.clo`, `imran.ops` (client admins); `arjun.rider`, `priya.store`,
`karthik.forklift` (workers). Demo login is off in production unless `SCK_DEMO_LOGIN=true`.

## Tests

```bash
cd api && pytest                                   # SQLite
TEST_DATABASE_URL=postgresql+psycopg://... pytest  # PostgreSQL
cd web && npm run typecheck && npm test
python web/e2e/smoke.py                            # Playwright walk of every page (needs a running API + preview)
python web/e2e/lms.py && python web/e2e/ops.py     # learner and admin flows end to end
python web/e2e/a11y.py                             # axe-core WCAG 2.2 AA scan at 1400 / 390 / 320 px
python web/e2e/crawl.py                            # every screen as five people, desktop + phone: errors, odd text, overflow
python web/e2e/devices.py <url> <out> 44 [phones|tablets|laptops|desktops|all]   # ~40 phone, tablet, laptop and zoom profiles (WebKit, Chromium, Firefox)
python web/e2e/keyboard.py <url>                    # focus ring, Esc closes drawer and dialogs
```

## Configuration

Environment variables, all prefixed `SCK_`: `DATABASE_URL`, `JWT_SECRET` (required in
production), `ENVIRONMENT`, `CORS_ORIGINS`, `STORAGE_DIR`, `FRONTEND_DIST`, `EXTRACTOR`
(`heuristic` or `ollama`), `OCR_ENGINE`, `DEMO_LOGIN`, `SEED_DEMO_DATA`, `SEED_HOST_SECRET`, `PUBLIC_URL` (web origin, used for SSO redirects), `CRON_SECRET`, `MAIL_BACKEND` (`outbox` or `smtp`).

See `docs/ARCHITECTURE.md` and `docs/RUNBOOK.md`.
