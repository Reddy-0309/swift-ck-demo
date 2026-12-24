"""The job queue. ``enqueue`` writes the job in the caller's transaction, or not at all."""

from __future__ import annotations

import random
from typing import Any

import procrastinate
from procrastinate import BaseRetryStrategy, RetryDecision
from procrastinate.jobs import Job

from app.core.db import TenantSession

# The API never opens this connector: it only passes its own connection to ``defer``.
app = procrastinate.App(connector=procrastinate.PsycopgConnector(kwargs={}))

QUEUES = ("critical", "default", "documents", "media", "reports", "retention")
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


def enqueue(db: TenantSession, task: str, **ids: str) -> int:
    """Arguments are ids only. Content and personal data stay in tenant tables."""
    driver: Any = db.connection().connection.driver_connection
    return int(
        app.configure_task(task, queue=TASKS[task], connection=driver).defer(
            tenant_id=db.tenant_id, **ids
        )
    )
