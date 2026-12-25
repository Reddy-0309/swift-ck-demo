"""Thin handlers. Each sets the tenant from the trusted payload, then calls one service."""

from __future__ import annotations

import logging
import uuid
from collections.abc import Iterator

from sqlalchemy import text
from sqlalchemy.dialects.postgresql import insert

from app.adapters import llm
from app.adapters.outbound import OutboundError
from app.core import telemetry
from app.core.db import TenantSession, session_scope, worker_engine
from app.core.security import utcnow
from app.jobs.queue import app, clock, task
from app.models import WorkerHeartbeat
from app.parsing import ParseError
from app.services import (
    checkpoints,
    field,
    grievance,
    limits,
    lti,
    mail,
    sso,
    uploads,
    usage,
    webhooks,
)
from app.services.billing import paper
from app.services.impact import document, publishing
from app.services.knowledge import events, extraction, media, review, search, sources
from app.services.learn import courseware, enrolment, progress, training, videos
from app.services.privacy import copying, requests, retention
from app.services.studio import builds, drafting, rights, tasks, workbench
from app.services.support import contracts

log = logging.getLogger("swift.jobs")
WORKER_NAME = "main"


def _tenants() -> Iterator[str]:
    with session_scope("", worker_engine()) as db:
        ids = [str(t) for t in db.scalars(text("SELECT core.tenant_ids()"))]
    yield from ids


@task("mail.send")
def send_mail(tenant_id: str, message_id: str) -> None:
    with session_scope(tenant_id, worker_engine()) as db:
        mail.send(db, uuid.UUID(message_id))


@task("upload.check")
def check_upload(tenant_id: str, upload_id: str) -> None:
    with session_scope(tenant_id, worker_engine()) as db:
        uploads.check(db, uuid.UUID(upload_id))


@task("source.read")
def read_source(tenant_id: str, source_id: str) -> None:
    with session_scope(tenant_id, worker_engine()) as db:
        source = sources.get(db, uuid.UUID(source_id))
        if source.status != "processing":
            return
        db.expunge(source)
    result = sources.read_file(source)
    with session_scope(tenant_id, worker_engine()) as db:
        sources.finish(db, uuid.UUID(source_id), result)


@task("source.extract")
def extract_guides(tenant_id: str, run_id: str) -> None:
    with session_scope(tenant_id, worker_engine()) as db:
        found = extraction.begin(db, uuid.UUID(run_id))
        if found is None:
            return
        run, source, pages = found
        engine = run.requested_engine
        db.expunge(source)
    with llm.counted() as used:
        result = extraction.compute(source, pages, engine)
    with session_scope(tenant_id, worker_engine()) as db:
        usage.ai(db, used.tokens)
        extraction.finish(db, uuid.UUID(run_id), result)


@task("media.slides")
def make_slides(tenant_id: str, media_id: str) -> None:
    with session_scope(tenant_id, worker_engine()) as db:
        job = media.slide_job(db, uuid.UUID(media_id))
    if job is None:
        return
    built, error = None, ""
    try:
        built = media.build_slides(job)
    except ParseError as exc:
        error = exc.code
    with session_scope(tenant_id, worker_engine()) as db:
        media.finish_slides(db, uuid.UUID(media_id), built, error)


@task("courseware.unpack")
def unpack_courseware(tenant_id: str, courseware_id: str) -> None:
    with session_scope(tenant_id, worker_engine()) as db:
        job = courseware.job(db, uuid.UUID(courseware_id))
    if job is None:
        return
    found, error = None, ""
    try:
        found = courseware.unpack(job)
    except ParseError as exc:
        error = exc.code
    with session_scope(tenant_id, worker_engine()) as db:
        courseware.finish(db, uuid.UUID(courseware_id), found, error)


@task("video.convert")
def convert_video(tenant_id: str, video_id: str) -> None:
    with session_scope(tenant_id, worker_engine()) as db:
        job = videos.job(db, uuid.UUID(video_id))
    if job is None:
        return
    found, error = None, ""
    try:
        found = videos.convert(*job)
    except ParseError as exc:
        error = exc.code
    with session_scope(tenant_id, worker_engine()) as db:
        videos.finish(db, uuid.UUID(video_id), found, error)


@task("conversion.draft")
def draft_conversion(tenant_id: str, conversion_id: str) -> None:
    with session_scope(tenant_id, worker_engine()) as db:
        found = workbench.begin(db, uuid.UUID(conversion_id))
        if found is None:
            return
        row, source = found
        title, engine = source.title, row.requested_engine
        pages = extraction.page_texts(list(sources.texts(db, source.id)))
    with llm.counted() as used:
        result = drafting.compute(title, pages, engine)
    with session_scope(tenant_id, worker_engine()) as db:
        usage.ai(db, used.tokens)
        workbench.finish(db, uuid.UUID(conversion_id), result)


@task("build.render")
def render_build(tenant_id: str, build_id: str) -> None:
    with session_scope(tenant_id, worker_engine()) as db:
        job = builds.job(db, uuid.UUID(build_id))
    if job is None:
        return
    pages, error = None, ""
    try:
        pages = builds.render(job)
    except ParseError as exc:
        error = exc.code
    with session_scope(tenant_id, worker_engine()) as db:
        builds.finish(db, uuid.UUID(build_id), pages, error)


@task("report.make")
def make_report(tenant_id: str, report_id: str) -> None:
    with session_scope(tenant_id, worker_engine()) as db:
        found = publishing.begin(db, uuid.UUID(report_id))
    if found is None:
        return
    pdf = document.render(found)
    with session_scope(tenant_id, worker_engine()) as db:
        publishing.finish(db, uuid.UUID(report_id), pdf)


def _print(tenant_id: str, invoice_id: str, *, credit: bool) -> None:
    row_id = uuid.UUID(invoice_id)
    with session_scope(tenant_id, worker_engine()) as db:
        found = paper.begin(db, row_id, credit=credit)
    if found is None:
        return
    pdf = paper.render(found)
    with session_scope(tenant_id, worker_engine()) as db:
        paper.finish(db, row_id, pdf, credit=credit)


@task("invoice.print")
def print_invoice(tenant_id: str, invoice_id: str) -> None:
    _print(tenant_id, invoice_id, credit=False)


@task("invoice.print_credit")
def print_credit_note(tenant_id: str, invoice_id: str) -> None:
    _print(tenant_id, invoice_id, credit=True)


@task("privacy.copy")
def make_copy(tenant_id: str, request_id: str) -> None:
    row_id = uuid.UUID(request_id)
    with session_scope(tenant_id, worker_engine()) as db:
        found = requests.begin_copy(db, row_id)
    if found is None:
        return
    size = copying.store(found, requests.copy_key(tenant_id, row_id))
    with session_scope(tenant_id, worker_engine()) as db:
        requests.finish_copy(db, row_id, size)


@task("privacy.erase")
def erase_person(tenant_id: str, request_id: str) -> None:
    with session_scope(tenant_id, worker_engine()) as db:
        requests.erase(db, uuid.UUID(request_id))


@task("retention.purge")
def purge(tenant_id: str, purge_id: str) -> None:
    row_id = uuid.UUID(purge_id)
    with session_scope(tenant_id, worker_engine()) as db:
        people = retention.due_people(db, row_id)
    done = 0
    for user_id in people:
        with session_scope(tenant_id, worker_engine()) as db:
            done += retention.erase_person(db, user_id)
    with session_scope(tenant_id, worker_engine()) as db:
        retention.finish(db, row_id, done)


@task("learn.rules")
def run_rules(tenant_id: str) -> None:
    with session_scope(tenant_id, worker_engine()) as db:
        enrolment.run_rules(db)


class NotSent(RuntimeError):
    """Another system did not take what we sent. The job runs again later."""


@task("webhook.send")
def send_webhook(tenant_id: str, delivery_id: str) -> None:
    with session_scope(tenant_id, worker_engine()) as db:
        job = webhooks.job(db, uuid.UUID(delivery_id))
    if job is None:
        return
    status, problem = webhooks.send(job)
    with session_scope(tenant_id, worker_engine()) as db:
        again = webhooks.finish(db, uuid.UUID(delivery_id), status, problem)
    if again:
        raise NotSent(problem)


@task("lti.grade")
def send_grade(tenant_id: str, grade_id: str) -> None:
    with session_scope(tenant_id, worker_engine()) as db:
        job = lti.grade_job(db, uuid.UUID(grade_id))
    if job is None:
        return
    problem = lti.send_grade(job)
    with session_scope(tenant_id, worker_engine()) as db:
        lti.grade_done(db, uuid.UUID(grade_id), problem)
    if problem:
        raise NotSent(problem)


@task("lti.people")
def read_people(tenant_id: str, roster_id: str) -> None:
    with session_scope(tenant_id, worker_engine()) as db:
        job = lti.people_job(db, uuid.UUID(roster_id))
    if job is None:
        return
    found, problem = [], None
    try:
        found = lti.fetch_people(*job)
    except OutboundError as exc:
        problem = exc.reason
    with session_scope(tenant_id, worker_engine()) as db:
        lti.people_done(db, uuid.UUID(roster_id), found, problem)


def beat(db: TenantSession) -> None:
    now = utcnow()
    db.execute(
        insert(WorkerHeartbeat)
        .values(name=WORKER_NAME, at=now)
        .on_conflict_do_update(index_elements=["name"], set_={"at": now})
    )


@app.periodic(cron="* * * * *")
@clock("system.heartbeat", "critical")
def heartbeat(timestamp: int) -> None:
    with session_scope("", worker_engine()) as db:
        beat(db)


@app.periodic(cron="7 * * * *")
@clock("audit.checkpoint", "default")
def checkpoint(timestamp: int) -> None:
    failed = []
    for tenant_id in _tenants():
        try:
            with session_scope(tenant_id, worker_engine()) as db:
                checkpoints.write(db)
        except Exception:  # one tenant's failure must not stop the others
            log.exception("audit checkpoint failed", extra={"tenant_id": tenant_id})
            failed.append(tenant_id)
    if failed:
        raise RuntimeError(f"{len(failed)} audit checkpoints failed")


@app.periodic(cron="13 20 * * *")
@clock("audit.verify", "reports")
def verify_audit(timestamp: int) -> None:
    """Every night, before the working day in India: read each chain from its first entry."""
    broken = 0
    for tenant_id in _tenants():
        try:
            with session_scope(tenant_id, worker_engine()) as db:
                found = checkpoints.verify(db)
            if not found.ok:
                log.error(
                    "audit chain is broken: %s", found.problem, extra={"tenant_id": tenant_id}
                )
            telemetry.CHAINS.labels("sound" if found.ok else "broken").inc()
            broken += not found.ok
        except Exception:
            log.exception("audit check failed", extra={"tenant_id": tenant_id})
            telemetry.CHAINS.labels("unchecked").inc()
            broken += 1
    if broken:
        raise RuntimeError(f"{broken} audit chains are broken or could not be checked")


@app.periodic(cron="23 * * * *")
@clock("system.sweep", "retention")
def sweep(timestamp: int) -> None:
    limits.sweep()
    for tenant_id in _tenants():
        with session_scope(tenant_id, worker_engine()) as db:
            uploads.expire_abandoned(db)
            review.start_due(db)
            search.index_missing(db)
            events.forget_old(db)
            field.forget_old(db)
            sso.forget_old(db)
            webhooks.forget_old(db, utcnow())
            progress.count_waiting(db)
            courseware.forget_old(db)
            requests.sweep(db)
            retention.repeat(db)


@app.periodic(cron="*/10 * * * *")
@clock("grievance.clocks", "default")
def grievance_clocks(timestamp: int) -> None:
    """Warnings and missed deadlines. Each organisation runs alone, so a failure stays there."""
    failed = 0
    for tenant_id in _tenants():
        try:
            with session_scope(tenant_id, worker_engine()) as db:
                grievance.tick(db, utcnow())
        except Exception:
            log.exception("grievance clocks failed", extra={"tenant_id": tenant_id})
            failed += 1
    if failed:
        raise RuntimeError(f"{failed} grievance runs failed")


@app.periodic(cron="41 * * * *")
@clock("usage.hourly", "default")
def metering(timestamp: int) -> None:
    """Seats, languages and storage, then warnings. Each organisation runs alone."""
    failed = 0
    for tenant_id in _tenants():
        try:
            with session_scope(tenant_id, worker_engine()) as db:
                usage.measure(db, utcnow())
                telemetry.STORED.labels(tenant_id).set(usage.storage_today(db, utcnow()))
                usage.warn(db, utcnow())
        except Exception:
            log.exception("metering failed", extra={"tenant_id": tenant_id})
            failed += 1
    if failed:
        raise RuntimeError(f"{failed} metering runs failed")


@app.periodic(cron="11 * * * *")
@clock("learn.hourly", "default")
def learning(timestamp: int) -> None:
    """Rules, reminders and licences. Each organisation runs alone, so a failure stays there."""
    failed = 0
    for tenant_id in _tenants():
        try:
            with session_scope(tenant_id, worker_engine()) as db:
                enrolment.run_rules(db)
            with session_scope(tenant_id, worker_engine()) as db:
                enrolment.remind(db)
                training.remind(db)
            with session_scope(tenant_id, worker_engine()) as db:
                enrolment.renew_due(db)
            with session_scope(tenant_id, worker_engine()) as db:
                rights.remind(db)
            with session_scope(tenant_id, worker_engine()) as db:
                contracts.remind(db)
            with session_scope(tenant_id, worker_engine()) as db:
                tasks.remind(db)
            with session_scope(tenant_id, worker_engine()) as db:
                publishing.make_due(db)
        except Exception:
            log.exception("learning run failed", extra={"tenant_id": tenant_id})
            failed += 1
    if failed:
        raise RuntimeError(f"{failed} learning runs failed")


@app.periodic(cron="*/10 * * * *")
@app.task(name="system.retry_stalled", queue="critical", queueing_lock="system.retry_stalled")
async def retry_stalled(timestamp: int) -> None:
    """Jobs whose worker died. Handlers are safe to run twice."""
    for job in await app.job_manager.get_stalled_jobs(seconds_since_heartbeat=120):
        await app.job_manager.retry_job(job)
