"""The job queue. ``enqueue`` writes the job in the caller's transaction, or not at all."""

from __future__ import annotations

import functools
import random
from collections.abc import Callable
from typing import Any

import procrastinate
from procrastinate import BaseRetryStrategy, RetryDecision
from procrastinate.jobs import Job

from app.core import telemetry
from app.core.db import TenantSession

# The API never opens this connector: it only passes its own connection to ``defer``.
app = procrastinate.App(connector=procrastinate.PsycopgConnector(kwargs={}))

QUEUES = ("critical", "default", "documents", "media", "reports", "retention")
#: Long work. One organisation runs at most LANES of these at once in each queue, so its large
#: import cannot hold up the others.
HEAVY = ("documents", "media", "reports", "retention")
LANES = 2
#: Task name to queue. Names are stable: queued jobs outlive a deployment.
TASKS = {
    "mail.send": "default",
    "upload.check": "documents",
    "source.read": "documents",
    "source.extract": "documents",
    "media.slides": "media",
    "courseware.unpack": "documents",
    "video.convert": "media",
    "learn.rules": "default",
    "lti.grade": "default",
    "lti.people": "default",
    "webhook.send": "default",
    "build.render": "documents",
    "report.make": "reports",
    "invoice.print": "reports",
    "invoice.print_credit": "reports",
    "conversion.draft": "documents",
    "privacy.copy": "reports",
    "privacy.erase": "retention",
    "retention.purge": "retention",
}


class Backoff(BaseRetryStrategy):
    """Waits about 10 s, 40 s, 3 min, 11 min and 43 min, spread out so retries do not line up."""

    max_attempts = 6

    def get_retry_decision(self, *, exception: BaseException, job: Job) -> RetryDecision | None:
        if job.attempts + 1 >= self.max_attempts:
            return None
        wait = 10 * 4**job.attempts
        return RetryDecision(retry_in={"seconds": int(wait * random.uniform(0.8, 1.2))})  # noqa: S311


def task(name: str) -> Callable[[Callable[..., None]], Any]:
    """A job that ``enqueue`` can start. ``trace`` says which request asked for it."""

    def wrap(work: Callable[..., None]) -> Any:
        return app.task(name=name, queue=TASKS[name], retry=Backoff())(_watched(name, work))

    return wrap


def clock(name: str, queue: str) -> Callable[[Callable[..., None]], Any]:
    """A job that runs by the clock, once at a time."""

    def wrap(work: Callable[..., None]) -> Any:
        return app.task(name=name, queue=queue, queueing_lock=name)(_watched(name, work))

    return wrap


def _watched(name: str, work: Callable[..., None]) -> Callable[..., None]:
    for outcome in ("done", "failed"):
        telemetry.JOBS.labels(name, outcome)  # there from the start, at zero

    @functools.wraps(work)
    def run(*args: Any, trace: str = "", **ids: Any) -> None:
        with telemetry.job(name, trace, ids.get("tenant_id")):
            work(*args, **ids)

    return run


def enqueue(db: TenantSession, task: str, **ids: str) -> int:
    """Arguments are ids only. Content and personal data stay in tenant tables."""
    driver: Any = db.connection().connection.driver_connection
    queue = TASKS[task]
    lock = f"{db.tenant_id}:{queue}:{random.randrange(LANES)}" if queue in HEAVY else None  # noqa: S311
    # "mutex": a job that waits for its next attempt does not hold up the ones behind it.
    return int(
        app.configure_task(
            task, queue=queue, lock=lock, lock_mode="mutex", connection=driver
        ).defer(tenant_id=db.tenant_id, trace=telemetry.carry(), **ids)
    )
