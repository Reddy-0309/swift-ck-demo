# Runbooks

One section for each alert in `infra/monitoring/alerts.yml`. **page** means now; **ticket** means the next working hours.

Commands run in the API image with the production settings, for example
`docker compose run --rm api python -m app.cli audit-verify`. Locally, open the dashboard at
<http://localhost:3000/d/swift-service> and the traces at <http://localhost:16686>.

**Follow one request.** An error message on screen shows a reference. Search the logs for that `correlation_id`: the request, its jobs
and their errors carry it. The same id is on the trace, and on the Sentry report as a tag. Logs hold no names, answers
or uploaded text. If you need to know who was affected, use the audit page with the entity id, not the logs.

**Tell people.** For every page that lasts more than 15 minutes, name one person who writes to clients. If personal data may have been read
by somebody else, start [Personal data incident](#personal-data-incident) at once; its clock starts when you first know.

## ServiceDown
**page.** A process does not answer the monitoring system.
1. `docker compose ps` and the last log lines of the container. "Refusing to start" lists each missing or weak setting by name.
2. After a deployment: go back to the previous image. Migrations fit the previous release, so the database stays as it is.
3. If only `content` is down, courses do not open but guidance and sign-in work. If only `worker` is down, see [WorkerSilent](#workersilent).

## ErrorRate
**page.** More than 1% of requests fail with 5xx.
1. Dashboard, "Errors nobody handled". If the kind is `permission`, go to [PermissionErrors](#permissionerrors).
2. `GET /api/health/ready` names the part that fails: database, storage or worker.
3. Open the newest Sentry report or the log line "unhandled error". It has the error type and the place in the code.
4. If it began with a deployment, go back.

## GuidanceErrors
**page.** Workers or host applications get an error in place of a guide. This has priority over every other fault, because the
work goes on without the guide.
1. Check `/api/health/ready`, then the errors as in [ErrorRate](#errorrate).
2. Tell the client's contact. Phones with an offline copy still show it until its time limit.
3. Never answer from an older version or another language by hand. A missing answer is safer than a wrong one.

## SlowAnswers
**ticket.** One request in twenty takes more than 0.5 s.
1. Dashboard, "Slowest routes". Open a slow trace and compare `db.ms` with the whole time, and look at `db.queries`.
2. Many queries: a list grew and its page asks once per row. Few slow queries: read the plan with `EXPLAIN (ANALYZE, BUFFERS)`, with `app.current_tenant` set.
3. If every route is slow, check the processor and connections of the database.

## ManyAbstentions
**ticket.** More than half of the questions in an hour got no guide.
1. Dashboard, "Questions without an answer, by reason".
2. `NO_APPROVED_MATCH`: a new team or application asks about work that has no guide. Its list is on the needs page.
3. A sudden jump for one reason after a deployment or a withdrawal: check what was withdrawn on the audit page.

## WorkerSilent
**page.** No worker ran a job for three minutes. Mail, uploads, reports and deadlines wait. Nothing is lost.
1. Look at the worker's last log lines. If it ran out of memory or disk, a video or a package is the likely cause; `/work` needs room for the largest video twice.
2. Restart it. Jobs that were cut off start again by themselves after two minutes, and running twice does no harm.

## QueueOld
**ticket.** Jobs wait more than 5 minutes (`critical`, `default`) or an hour (the others).
1. Dashboard, "Waiting jobs". A long `media` queue after a large upload is normal.
2. Start another worker, for example with `SCK_WORKER_QUEUES=media`, so that long jobs do not hold up mail.

## JobsGivenUp
**ticket.** A job failed at all six attempts within the last hour.
1. `python -m app.cli jobs failed` lists them. Search the logs for `"job failed"`. The `task` and `correlation_id` lead to the request that asked for it.
2. `mail.send`: check the mail service. `webhook.send`, `lti.*`: the client's system refuses; tell the client. `upload.check`, `source.read`: a file that cannot be read; the person sees this on the screen.
3. When the cause is gone, run `python -m app.cli jobs retry --id <number>` or `--all`. Do not change the queue tables by hand.

## PermissionErrors
**page.** The database refused a table, a column or a row. Row-level security stopped something our code should not have asked for.
1. Assume a fault in our code or an attack until you know more. The log line has the route, the organisation and the place in the code.
2. If it began with a deployment, go back now.
3. The barrier held, so nothing was shown. Check the hour before for the same route anyway. If anything was shown to the wrong organisation, start [Personal data incident](#personal-data-incident).

## ReplayAttempts
**page.** Used refresh tokens or host claims arrive again.
1. Audit page, `auth.refresh_reused` or `host.claim_refused`. The reused session has already ended by itself.
2. One host application: its key or a claim leaked, or its clock is wrong. Call the client and change the key; the old key stops at once.
3. Many people of one organisation: end their sessions and ask them to sign in again.

## SignInFailures
**ticket.** More than 100 failed sign-ins in ten minutes. Accounts lock for longer after each failure, and addresses are limited.
1. Audit page, by organisation. One organisation at the start of a shift is usually a forgotten password after a change.
2. Many accounts from few addresses: block the addresses at the edge.

## AuditChainBroken
**page.** An audit chain does not match its copy in write-once storage, or could not be read.
1. Run `python -m app.cli audit-verify`. It names the organisation and the first entry that does not fit.
2. "Could not be checked" in the log is a storage or database fault, not a changed entry. Repair that and run it again.
3. If an entry changed: do not write to that table and do not restore over it. Keep a copy of the database as it is, list everyone who had the owner role's password, and treat it as a security incident.

## AuditNotChecked
**ticket.** The nightly check did not finish for a day. Look for `audit.verify` in the worker's log, then run `python -m app.cli audit-verify`.

## DeadlineMissed
**ticket.** The legal deadline of a complaint passed without an answer. Tell the Grievance Officer the ticket number, which is on
the complaints page. The entry in the audit chain stays, so record the reason in the ticket.

## StorageGrowth
**ticket.** Stored files grew by half in a week. The dashboard shows which organisation. Compare with its plan on the usage page, and
tell the project lead if the growth is not a planned delivery.

## Personal data incident

1. **Contain.** Suspend the accounts, keys or organisation concerned. Suspending ends all sessions at once.
2. **Keep evidence.** Copy the logs, the audit entries and a database snapshot before anything is repaired. Note times in UTC.
3. **Find the extent.** Which organisations, how many people, which kinds of data, from when to when.
4. **Tell the client,** who is the data fiduciary, without delay and within the time in the contract. The client tells the Data
   Protection Board and the people. Where Swift is the fiduciary (its own staff), Swift does. **The wording and the exact deadlines wait for the legal review in SECURITY §11.**
5. **Report to CERT-In** within 6 hours if the event is on its list. Legal confirms which events are.
6. **Afterwards:** write what happened, why it was possible and what now prevents it. Add a test that fails without the repair.

## Change a key

| Key | Steps | Effect |
|---|---|---|
| `SCK_JWT_SECRET` | Put the old value in `SCK_JWT_SECRET_PREVIOUS`, set the new one, deploy. After 20 minutes remove the old one | Nobody is signed out |
| `SCK_FERNET_KEY` | Put the new key **first**, a comma, then the old key. Deploy. Run `python -m app.cli reseal`. Remove the old key | Client sign-in and one-time codes go on |
| `SCK_HOST_KEY_PEPPER` | Set a new value, deploy, then make a new key for each host application | **Every host key stops.** Agree on a time with clients |
| `SCK_PACKAGE_SIGNING_PRIVATE_KEY` | Give clients the new public key first, deploy, then make packages again | Packages that are already installed stay valid with the old public key |
| Database passwords | `ALTER ROLE … PASSWORD`, then change the address and restart | A short interruption |
| Storage keys | Make a second key, change the setting, restart, remove the first | None |

If a key leaked, do not leave the old value in place for the overlap: accept that people sign in again.
