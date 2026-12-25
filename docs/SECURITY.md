# Swift Platform v2: security and privacy design

Status: **approved**, with §11 open before go-live. This is a design, not evidence that controls exist. Each control becomes
real when its slice in [BACKLOG.md](BACKLOG.md) passes its tests.

Legal references need review by Indian, EU, US and Gulf counsel. The text of the DPDP Rules 2025 and Swift's
published privacy policy could not be opened while writing this; [§8](#8-privacy-and-data-protection) marks what is unconfirmed.

## 1. What we protect

| Asset | Worst outcome |
|---|---|
| Approved safety guidance | A worker follows wrong or withdrawn steps and is hurt |
| Client source documents | Confidential procedures leak to a competitor |
| Learner records and certificates | False compliance evidence; privacy breach |
| Children's data | Unlawful processing |
| Credentials, host and signing keys | Impersonation of a client or of Swift |
| Audit trail | Swift cannot prove who approved what |

## 2. Trust boundaries

```mermaid
flowchart LR
  U["Browsers and field devices"] -->|"1"| APP["API"]
  P["Uploaded package JavaScript"] -->|"2"| CG["Content gateway"]
  H["Client host servers"] -->|"3"| APP
  D["Uploaded documents"] -->|"4"| WK["Worker"]
  WK -->|"5"| AI["AI adapter"]
  APP -->|"6"| DB[("Tenant data")]
  S["Swift staff"] -->|"7"| APP
```

Everything that crosses a numbered line is untrusted, including package JavaScript, document text and model output.

**The one place that reads across clients** is Swift's portfolio console. It uses a database user of its own, `swift_portfolio`, that can
read three views in the schema `portfolio` and nothing else. The views belong to `swift_definer`, which may read only listed columns:
no name, address, answer or text is among them. Training figures appear only for at least five people and leave out people under 18.
Without `SCK_PORTFOLIO_DATABASE_URL` the console is off.

## 3. Threats and controls

| # | Threat | Control | Proof |
|---|---|---|---|
| T1 | A user reads another tenant's record by changing an id | Repository filter, forced RLS, composite keys; 404 rather than 403 | Two-tenant test for every route and table |
| T2 | Staff access to clients is abused | Assignment check, one tenant at a time, audited entry, MFA | Unassigned staff get 404; entry is in the audit log |
| T3 | An author approves their own work | Service rule and database trigger | Attempt through API and direct SQL |
| T4 | A stolen token is used | 15 min token in memory, session check per request, refresh rotation with reuse detection | Reused refresh token ends the session family |
| T5 | Password guessing | Rate limits by account, IP and tenant; increasing lockout; same reply for unknown users | Timing and response tests |
| T6 | A package steals session or tenant data | Separate origin per package, host-only cookies, CSP, no app credentials on that origin | Hostile package fixture |
| T7 | A malicious zip, Office file or image | Quarantine, magic bytes, limits, `defusedxml`, isolated worker | Zip-bomb, traversal, symlink and XXE fixtures |
| T8 | A document instructs the AI | Text is data, no tools, strict schema, citation check, human approval | Injection corpus |
| T9 | Someone forges or replays a host claim | HMAC key check, short claim, `jti`, sealed secret | Replay, expiry, wrong issuer, `alg=none` |
| T10 | A stale Model A package shows withdrawn steps | Signature, `expires_at`, deployment report, key revocation | Reference host refuses expired or altered packages |
| T11 | Faked course completion | Server-side state, plausibility flags that a person checks | Instant completion, more time than the clock allows, backward jump, impossible score |
| T12 | Spreadsheet formula in an export | One export helper prefixes risky text cells | All six trigger characters |
| T13 | Audit history is altered | Hash chain, insert-only grants, write-once checkpoints | Edit, delete, reorder, truncate |
| T14 | Server-side request forgery through SSO, webhooks or links | HTTPS only, block private and metadata addresses after DNS resolution, no redirects | DNS rebinding and redirect tests |
| T15 | Restricted guidance is revealed by errors, counts or search | Permission before ranking, statistics only over what the person may read, same reply as "does not exist" for searches, small-count suppression. Exact context keys get `RESTRICTED_ROLE` without details | Leak suite |
| T16 | One tenant exhausts shared resources | Quotas, per-tenant job limits, request limits | Load test |
| T17 | Demo accounts reach production | Seed code absent from the production image; start-up check | Production image test |
| T18 | A vulnerable dependency | Lock files, image pinning by digest, scans in CI | CI gate |
| T19 | A client sees internal notes, or a build that was not shared | Client screens have their own endpoints, and their schemas have no field for internal text, tasks or makers | Client reviewer reads every review endpoint; browser test |
| T20 | Work goes out without the client's or QA's agreement | Sign-off belongs to the hash of one build; makers cannot sign; publishing compares the hash with the present content | New build, changed content, own work, direct SQL |
| T21 | A translation file brings XXE, wrong values or an approval | `defusedxml`, size limit, codes and numbers compared, a file never sets a state above "in progress" | Hostile XLIFF, round trip |
| T22 | The complaint form is used to find people, to flood an inbox or to read a stranger's case | Same answer for every address, a random code of 80 bits, 20 requests per IP per minute, 6 mails per address and hour, no text in mail | Same-answer, wrong-code, flooding and cross-tenant tests |
| T23 | Logs, traces or error reports carry personal data, answers or keys to a monitoring service | Named fields only, reports built from an allowed list, library lines filtered, labels from the code | Planted data in requests, jobs and library lines |
| T24 | Somebody changes the bank account on invoices, or an issued invoice, to redirect money | Settings approved by a second person with a recent sign-in, copied into each invoice; triggers keep invoices and payments fixed | Own approval, old sign-in, direct SQL |
| T25 | Swift bills work that the plan includes, orders maintenance in the client's name, shows internal notes to the client, or a lapsed contract silences a report of danger | The plan decides by rule and nobody can overrule it; the client orders and accepts; the client's answers have no field for notes; a danger is always accepted; checks and triggers in the database | Wrong-role, stale-screen, direct-SQL and no-cover tests |
| T26 | A build with a serious defect is released, because somebody hides it, makes it smaller, closes their own fix or tests their own work. Or a test address carries a password or token to everybody who can read the build | Only QA closes a defect or makes it smaller, never the person who fixed it or worked on the newest build; a retest needs a newer build; triggers keep finished runs and closed defects; the release reads the defects again at sign-off, when moving on and when publishing; an address is https without user name, question mark or `#`, and the server never opens it | Own-work, old-build, direct-SQL, late-defect and address tests |
| T27 | A remark for the team reaches the client, a mail shows what was written, somebody changes the hours of another person or of a closed month, or a lesson or a search shows one client's work to another | A message is for the team or for the client from the start and never changes; the client has routes of its own; mails say only that there is a message; hours of others look as if they were not there, and a trigger keeps closed ones; a second person confirms a lesson, the platform refuses the client's name, project title and number, and the copy names no source; the search reads one client and Swift's own collection | Wrong-role, other-client, direct-SQL and mail-content tests |

`api/tests/security/threats.py` names the tests for each line, and `pytest -m security` runs them. A line without a test fails the build.

## 4. Secrets and keys

In production the application refuses to start if a required value is missing, too short, a known example, or equal
to another secret. It never derives one secret from another.

| Variable | Purpose | Requirement | Rotation |
|---|---|---|---|
| `SCK_JWT_SECRET` | Access tokens | ≥ 32 random bytes | Current and previous accepted for 15 min |
| `SCK_FERNET_KEY` | Seals OIDC client secrets, host signing secrets, TOTP seeds, webhook secrets | Fernet key, ordered list | Add new first, re-seal by CLI, remove old |
| `SCK_PACKAGE_SIGNING_PRIVATE_KEY` | Signs Model A packages | Ed25519 | `key_id` in manifest; old public keys stay published until packages expire |
| `SCK_HOST_KEY_PEPPER` | HMAC-SHA256 of host API keys | ≥ 32 random bytes | All hosts need new keys, because the key itself is not stored |

- Production also requires database, storage and SMTP credentials, HTTPS origins, and different app and content hosts.
- Secrets come from the platform's secret manager. `.env.example` holds names and generation commands only.
- Host API keys and signing secrets are shown once. **The prototype stored host signing secrets in clear text and seeded demo
  values; no prototype key may be reused.**
- **Emergency rotation:** disable the affected key, rotate, end sessions, record the event. The steps are in [RUNBOOKS.md](RUNBOOKS.md) and are rehearsed.

## 5. Sign-in and sessions

- **Passwords:** Argon2id, minimum 12 characters, checked against a bundled list of common passwords. Workers without email
  use a login id and a one-time code from their admin.
- **Access token:** 15 min, in browser memory only, carrying a session id. Every request checks that the session is still
  valid, so logout and revocation work at once rather than after 15 minutes.
- **Refresh token:** random 256-bit value, stored hashed, rotated on use, in a `__Host-` cookie with `HttpOnly; Secure;
  SameSite=Lax`. Refresh and logout also check `Origin`. If an old token is reused, all sessions in that family end. A
  short grace period handles two browser tabs refreshing together. A phone can lose the answer to a refresh, so the old token is
  also accepted, and exchanged again, while nobody has used what the answer held. If the lost answer turns up elsewhere later, the
  sessions end.
- **MFA:** TOTP with single-use recovery codes. Required for Swift `admin`; tenants can require it for `sme`,
  `hazard_reviewer` and `client_admin`. A code cannot be used twice. Since P7.2 all Swift staff and client administrators need it 14 days
  after their first sign-in (D-19); demo organisations outside production are exempt.
- **Step-up:** key rotation, SSO changes, bulk export, erasure, lowering risk, signing an agreement, accepting a quotation and letting a project start without its papers ask for a recent sign-in. Signing also needs an authenticator.
- **SSO:** authorization code with PKCE, `state` and `nonce`; validate issuer, audience, signature and time with 60 s of
  tolerance. Accounts are matched by issuer and subject, never by email alone. New accounts need an allowed domain
  and a verified email, and always start as `worker`.
- **SCIM:** a separate token per tenant, stored hashed. Deprovisioning ends sessions at once. SCIM never gives a role, and cannot
  change the sign-in name or address of anyone who holds more than `worker`.
- **LTI 1.3:** registered issuer, client and deployment; single-use nonce; no role above `learning_lead` from an LTI claim. People are
  known by issuer and subject. A launch does not count as a recent sign-in for step-up. The launch cookie is `SameSite=None`,
  because the learning system posts from its own site; it lasts 10 minutes, works once and is not a session.
- **Webhooks:** each one has its own signing key, shown once. The signature covers the event id and the time, so receivers can refuse old messages.
- **Production has no** persona picker, unauthenticated bootstrap, API docs page or HTTP route that changes the schema.

### Rate limits (starting values)

| Route | Limit |
|---|---|
| Sign-in | 5 failures per account in 15 min, then increasing lockout; 30 failures and 300 sign-ins per IP per min, so that a whole shift can start from one address |
| Session refresh | 1,200 per IP per min. The token is 256 random bits, so guessing is no concern |
| SSO start and callback | 240 per IP per min, for the same reason |
| Resolve | 60 per user per min; 600 per host per min |
| Imports and uploads | 10 per user per hour; 60 pictures of defects per user per hour |
| Messages in projects | 60 per user per hour |
| Search in past work | 60 per user per min |
| Public certificate check, grievance form | 20 per IP per min |
| LTI launch | 240 per IP per min, because a whole school shares one address |
| SCIM | 1,200 per tenant per min |
| Check-in | 10 per person per min |
| Questions to instructors | 10 per person per hour |

Many workers in one shop or depot share an IP address, so IP limits are deliberately loose and account limits do the main work.
Counters live in PostgreSQL. Lockout is temporary, so an attacker cannot lock someone out for good.

## 6. Files, packages and exports

| Input | Limits (starting values) |
|---|---|
| Course package | 500 MB compressed, 2 GB unpacked, 10,000 files, 100:1 ratio |
| Document | 50 MB, 1,000 pages |
| File of a project task | 50 MB, 20 for each task. PDF, Word, PowerPoint, Excel or a picture |
| Video | 5 GB, 4 h |
| Image | 20 MB, 50 megapixels |

- Extraction counts real bytes as it writes and does not trust the size in the zip header. It rejects absolute paths, `..`, symlinks,
  devices, duplicate and case-colliding names, and nested archives.
- File type is checked from content. SVG is served as a download or sanitised, because it can contain script.
- The worker runs as non-root with a read-only filesystem, limited memory, CPU and time, and no route to private networks.
- Office macros never run. External references in documents are not fetched.
- Downloads use `Content-Disposition: attachment` and `nosniff`.
- **CSV:** text cells starting with `=`, `+`, `-`, `@`, tab or carriage return get a leading `'`. Real numeric columns are written as
  numbers, so a negative KPI value stays usable.

### Response headers

| Origin | Policy |
|---|---|
| App and API | Strict CSP: `script-src 'self'` and no inline script or style, so no nonce is needed; `frame-ancestors 'none'`, `X-Frame-Options: DENY`, HSTS, `Referrer-Policy: no-referrer`, restrictive `Permissions-Policy` |
| Content | CSP `sandbox` with scripts, its own origin, forms, popups, dialogs and downloads, and never top navigation; inline script and `eval` allowed, because authoring tools need them and the separate origin is the barrier; `connect-src 'self'`; `frame-ancestors` lists `'self'` and the app origin; service workers refused |

The brief asks for `frame-ancestors 'self'` on the player. On its own that would stop the app from embedding it, because the app is a
different origin, so the app origin is listed too. `allow-same-origin` is safe here only because each package has its own
host that holds no Swift credentials. Packages usually need inline script, so this origin allows it. A package that calls
outside services will fail until staff approve that address for the tenant.

## 7. AI controls

AI runs only in the worker, for authoring. The runtime path has no AI dependency, and CI enforces this.

1. Extracted text is scanned for instruction-like content, hidden or tiny text, and zero-width characters. Findings are
   shown to the reviewer. The scan is a warning, not the barrier.
2. Document text goes to the model as delimited data. The model has no tools, network access, secrets or other tenant's data.
3. Output must match a strict JSON schema.
4. Every item must cite a page and an excerpt that exists in the source. Items that fail are marked as uncited and cannot be submitted.
5. The result is a draft. A person approves it through the normal path, with source and draft side by side.
6. The model, version, prompt version and input hash are recorded for each draft.

The hosted-model rule is decision D-08. A hosted provider also needs a data-processing agreement, no training on inputs,
and an approved region.

## 8. Privacy and data protection

### Who is responsible for what

For client learners, the client normally decides why data is processed (data fiduciary or controller) and Swift processes it for
them. For its own website, prospects and staff, Swift is the fiduciary. The product follows that: a learner's request goes to
the client's admin, with Swift supporting and tracking it. Contracts must state this.

### Legal status

| Point | Basis | Status |
|---|---|---|
| DPDP Rules notified in November 2025; most duties start 18 months later, reported as May 2027 | News and law-firm summaries | Confirm dates in the Gazette, G.S.R. 846(E) |
| Rule 10: verifiable parental consent for under-18s | Secondary sources | Confirm text |
| Ban on tracking, behavioural monitoring and targeted advertising to children; possible exemptions for educational institutions | Understood to be in section 9 of the Act and a Schedule to the Rules, rather than Rule 10 | **Unconfirmed.** We assume no exemption applies |
| Breach: tell affected people and the Board without delay, detailed report in 72 h | Secondary sources | Confirm text |
| Grievance response within 90 days at most | Secondary sources | Swift's 30-day target is stricter |
| Logs kept at least one year | Secondary sources | Default is above this |
| Swift's own retention and grievance terms | Project brief | Compare with the live policy page |
| UAE and KSA privacy law | Not researched | Needed before a Gulf client goes live |

### Retention

| Data | Default | Then |
|---|---|---|
| Client content and learner records | While active, plus 7 years | Delete or anonymise |
| Prospects (enquiries) | 3 years from the day the enquiry closed | Delete |
| Financial and usage records | 7 years | Delete |
| Analytics events | 2 years | Keep only aggregates |
| Sessions and security logs | 1 year | Delete |
| Closed complaints | 3 years from the decision | Delete with their messages |
| Audit entries | 7 years after client ends | Remove up to a checkpoint |
| Backups | 35 days | Expire |

Tenants can change periods within approved limits. A purge starts with a dry run that lists counts, needs a second person's approval
the first time, respects legal holds and leaves an audit record. After the first approved run it repeats every 30 days by itself, until the
period changes.

Built in P6.4: guide use, sign-ins and mail, usage figures and closed accounts; closed complaints came with P6.5 and enquiries with P7.2. **Not built:** removing audit entries after 7 years, reminding sales
to close an enquiry that nobody touches, and the expiry of backups, which the hosting account must be set to.

### Requests and erasure

- **Access:** the worker builds a ZIP with JSON and readable files. The link needs sign-in and expires in 7 days. Other people's data is removed.
- **Erasure:** names, email, login id, employee id, free text and uploads are deleted or replaced. Learning results become anonymous.
  `actor_ref` stays, so the audit chain still verifies.
- **`actor_ref` is pseudonymous, not anonymous,** until the link to the person is gone. Audit `details` accept only listed fields, which
  keeps personal data out of a record that cannot be edited.
- **Refusal or delay** is possible when law or a legal claim requires the record, such as safety-training evidence. The reason is recorded and sent.
- Backups cannot be edited, so an erasure list is applied again after any restore. The list is a marker per person (organisation and user id, no
  name) in the audit bucket, outside the database backup. `python -m app.cli erase-again` applies it; see "After a restore" in ARCHITECTURE §15.
- An erasure needs a second person: the one who recorded the request cannot approve it, and nobody approves their own.
- **What stays:** name and position of a person on an agreement they signed, name on a quotation they answered (**a lawyer must confirm**), results without a name, audit entries under `actor_ref`, and text that staff wrote about work, such as project comments.
  People of a host app who were never linked to an account are known only by a digest, so a request cannot find them.

### People under 18

- `is_minor` comes from the client's roster or a date of birth, and only the flag is kept where possible.
- The account stays inactive until a parent's consent is verified. Consent is versioned and can be withdrawn.
- Leaderboards, streak nudges, behavioural analytics and "who is stuck" are off. Completion records for the course itself remain.
- A database constraint refuses an active account for a minor without a consent (D-12). The admin records how the parent was checked and where the
  proof is kept, never an ID number. **Which of the offered ways satisfies the law needs a legal decision.**
- Taking consent back closes the account and ends its sessions at once. When a person is marked as under 18, the same happens.
- No guide use, unanswered question, point or team figure is recorded for a minor. An unanswered question of theirs is lost to the owner of the guidance.

### Grievance clocks

| Event | Rule |
|---|---|
| Ticket received | Both clocks start, in UTC, on calendar time |
| Acknowledge | Within 72 hours; warnings at 24 h and 6 h left |
| Resolve | Within 30 days; warnings at 7 days and 2 days left |
| Waiting for the person | Shown, but the clock does **not** stop |
| Breach of SLA | Escalate to the Grievance Officer and Swift admin; the ticket keeps its breach record |

An automatic receipt does not count as acknowledgement. A named person must respond. Anyone can file without an
account, and the public form reveals nothing about whether a person is known to the system.

- A complaint belongs to the organisation it names. One that names none, or an unknown one, goes to Swift, and the answer looks the same.
- The person gets a random code once. It opens the complaint without an account and is stored as a hash. A complaint sent through the public form
  is never linked to an account, even when the address matches.
- "72 hours" and "30 days" include their last second. A job looks every 10 minutes; an answer given after the deadline is marked late at that
  moment as well, and the database refuses a late answer without the mark.
- Warnings go to the Grievance Officer and the administrators of the organisation. A missed deadline of a client also goes to Swift's, with the
  number of the complaint and the name of the client only.
- Nobody answers their own complaint, checked in the service and by the database.
- The names of the officers are settings. **Swift still has to name its own Grievance Officer.**

### CCPA and GDPR

The same tools cover access, deletion, correction and portability. Swift does not sell personal data or use it for advertising. Every
optional processing purpose has its own consent record. A processing register and subprocessor list are launch documents.

## 9. Incident response

1. Contain: revoke sessions and keys, disable a host or tenant integration, withdraw content.
2. Preserve logs and the audit checkpoint.
3. Assess tenants, people and data affected.
4. Notify clients under contract, and authorities and people within the legal limits confirmed above.
5. Correct, test and publish a review.

The steps, and those for each alert, are in [RUNBOOKS.md](RUNBOOKS.md).

**Wrong approved guidance is a safety incident, not a content bug.** Withdrawal comes first. The system then lists who viewed that version,
which hosts installed it and which offline devices have not reconnected, so the client can contact them.

## 10. Known limits

| Limit | What we do about it |
|---|---|
| A host can ignore Model A expiry | Reference verifier, contract terms, deployment status |
| A phone that never reconnects keeps its copy | Offline limits lock it in the app; reviewers see whose phone it is |
| A clock turned back while the app is closed can lengthen an offline limit | The latest time the app has seen is kept; going back before that locks everything |
| Offline encryption does not stop someone holding an unlocked phone | Short limits, no restricted content |
| Video can be recorded from the screen | Watermark for tracing |
| SCORM results come from the learner's browser and can be faked | Flags; use native quizzes, observation or proctoring for high-stakes proof |
| RLS does not stop full SQL injection as the app role | Bound parameters, linting, narrow roles |
| Swift's infrastructure admins can reach data | Least privilege, provider audit logs, MFA |
| Injection scanning misses new wording | Human approval is the barrier |
| Someone who holds a seat can check in with a code that a friend sends within 40 seconds | Staff see the list and correct it |
| SSO, SCIM and LTI do not say who is under 18 | Clients leave such groups out of these connections and add them by hand or import, with the consent of a parent |
| Some identity providers leave out `email_verified`, so new people cannot enter | Create them through SCIM or import |
| Pillow 13.0.0 has CVE-2026-137940, a crash in `ImageMath`, with no fixed version | Accepted on 2026-12-23. The function is never called and lint bans it. CI fails once a fix is released |

## 11. Before go-live

- [ ] External penetration test, including the content origin and tenant isolation
- [ ] Legal review of §8 and of the client data-processing agreement
- [x] Restore test with erasure replay: `infra/rehearsal/run.sh`, in CI
- [ ] The same restore on the hosting account, with its point-in-time recovery
- [x] Key rotation rehearsal: the same script changes every key
- [ ] Incident rehearsal with the people who will be on call
- [x] Production image contains no seed code or default secrets: checked in CI
- [ ] Offline app tried on a real low-cost Android phone
- [ ] Native review of every published translation
- [ ] Grievance Officer named and published
