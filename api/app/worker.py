"""Background worker: ``python -m app.worker``."""

from __future__ import annotations

import os
import sys
from datetime import timedelta

from procrastinate import PsycopgConnector

from app.core import telemetry
from app.core.config import get_settings
from app.core.db import session_scope, worker_engine
from app.core.logs import configure_logging
from app.core.security import utcnow
from app.jobs import tasks
from app.jobs.queue import app
from app.jobs.watch import Queue
from app.repositories import ops


def conninfo() -> str:
    s = get_settings()
    url = s.worker_database_url.get_secret_value() or s.database_url.get_secret_value()
    return url.replace("postgresql+psycopg://", "postgresql://", 1)


def healthy() -> bool:
    """Whether some worker ran a job in the last three minutes."""
    with session_scope("", worker_engine()) as db:
        at = ops.heartbeat(db, tasks.WORKER_NAME)
    return bool(at and utcnow() - at < timedelta(minutes=3))


def main() -> None:
    configure_logging()
    telemetry.configure("worker", Queue())
    queues = [q for q in os.environ.get("SCK_WORKER_QUEUES", "").split(",") if q] or None
    with session_scope("", worker_engine()) as db:
        tasks.beat(db)
    with app.replace_connector(PsycopgConnector(conninfo=conninfo())) as running:
        running.run_worker(
            queues=queues,
            concurrency=int(os.environ.get("SCK_WORKER_CONCURRENCY", "4")),
            delete_jobs="successful",
        )


if __name__ == "__main__":
    if "--check" in sys.argv:
        raise SystemExit(0 if healthy() else 1)
    main()
