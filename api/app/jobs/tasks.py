"""Thin handlers. Each sets the tenant from the trusted payload, then calls one service."""

from __future__ import annotations

import logging
import uuid
from collections.abc import Iterator

from sqlalchemy import text
from sqlalchemy.dialects.postgresql import insert

from app.core.db import TenantSession, session_scope, worker_engine
from app.core.security import utcnow
from app.jobs.queue import TASKS, Backoff, app
from app.models import WorkerHeartbeat
from app.services import checkpoints, limits, mail, uploads

log = logging.getLogger("swift.jobs")
WORKER_NAME = "main"


def _tenants() -> Iterator[str]:
    with session_scope("", worker_engine()) as db:
        ids = [str(t) for t in db.scalars(text("SELECT core.tenant_ids()"))]
    yield from ids


@app.task(name="mail.send", queue=TASKS["mail.send"], retry=Backoff())
def send_mail(tenant_id: str, message_id: str) -> None:
    with session_scope(tenant_id, worker_engine()) as db:
        mail.send(db, uuid.UUID(message_id))


@app.task(name="upload.check", queue=TASKS["upload.check"], retry=Backoff())
def check_upload(tenant_id: str, upload_id: str) -> None:
    with session_scope(tenant_id, worker_engine()) as db:
        uploads.check(db, uuid.UUID(upload_id))


def beat(db: TenantSession) -> None:
    now = utcnow()
    db.execute(
        insert(WorkerHeartbeat)
        .values(name=WORKER_NAME, at=now)
        .on_conflict_do_update(index_elements=["name"], set_={"at": now})
    )


@app.periodic(cron="* * * * *")
@app.task(name="system.heartbeat", queue="critical", queueing_lock="system.heartbeat")
def heartbeat(timestamp: int) -> None:
    with session_scope("", worker_engine()) as db:
        beat(db)


@app.periodic(cron="7 * * * *")
@app.task(name="audit.checkpoint", queue="default", queueing_lock="audit.checkpoint")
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


@app.periodic(cron="23 * * * *")
@app.task(name="system.sweep", queue="retention", queueing_lock="system.sweep")
def sweep(timestamp: int) -> None:
    limits.sweep()
    for tenant_id in _tenants():
        with session_scope(tenant_id, worker_engine()) as db:
            uploads.expire_abandoned(db)


@app.periodic(cron="*/10 * * * *")
@app.task(name="system.retry_stalled", queue="critical", queueing_lock="system.retry_stalled")
async def retry_stalled(timestamp: int) -> None:
    """Jobs whose worker died. Handlers are safe to run twice."""
    for job in await app.job_manager.get_stalled_jobs(seconds_since_heartbeat=120):
        await app.job_manager.retry_job(job)
