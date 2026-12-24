"""What the monitoring system reads about the queue. Asked at the moment of reading, so several
workers give the same answer and none of them goes stale."""

from __future__ import annotations

import logging
from collections.abc import Iterator

from prometheus_client.core import GaugeMetricFamily
from prometheus_client.registry import Collector
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.core.db import session_scope, worker_engine
from app.core.security import utcnow
from app.jobs.queue import QUEUES
from app.repositories import ops

log = logging.getLogger("swift.jobs")
_WAITING = text(
    """
    SELECT j.queue_name, count(*),
           coalesce(extract(epoch FROM now() - min(greatest(j.scheduled_at, e.at))), 0)
    FROM procrastinate_jobs j
    JOIN LATERAL (SELECT max(at) AS at FROM procrastinate_events WHERE job_id = j.id) e ON true
    WHERE j.status = 'todo' AND (j.scheduled_at IS NULL OR j.scheduled_at <= now())
    GROUP BY j.queue_name
    """
)
_FAILED = text(
    "SELECT count(*) FROM procrastinate_events WHERE type = 'failed'"
    " AND at > now() - interval '1 h'"
)


class Queue(Collector):
    def describe(self) -> Iterator[GaugeMetricFamily]:
        return iter(())  # do not ask the database while the process starts

    def collect(self) -> Iterator[GaugeMetricFamily]:
        waiting = GaugeMetricFamily(
            "swift_queue_waiting", "Jobs that could run now", None, ["queue"]
        )
        oldest = GaugeMetricFamily(
            "swift_queue_oldest_seconds", "How long the oldest of them has waited", None, ["queue"]
        )
        failed = GaugeMetricFamily("swift_jobs_given_up", "Jobs given up in the last hour")
        beat = GaugeMetricFamily(
            "swift_worker_silent_seconds", "Time since a worker last ran a job"
        )
        up = GaugeMetricFamily("swift_database_up", "Whether the worker can ask the database")
        try:
            with session_scope("", worker_engine()) as db:
                rows = {str(q): (n, float(age)) for q, n, age in db.execute(_WAITING)}
                failed.add_metric([], db.scalar(_FAILED) or 0)
                if at := ops.heartbeat(db, "main"):
                    beat.add_metric([], (utcnow() - at).total_seconds())
            for queue in QUEUES:
                count, age = rows.get(queue, (0, 0.0))
                waiting.add_metric([queue], count)
                oldest.add_metric([queue], age)
            up.add_metric([], 1)
        except SQLAlchemyError:
            log.exception("the queue could not be measured")
            up.add_metric([], 0)
        yield from (waiting, oldest, failed, beat, up)
