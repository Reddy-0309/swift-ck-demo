"""Background worker: ``python -m app.worker``."""

from __future__ import annotations

import os

from procrastinate import PsycopgConnector

from app.core.config import get_settings
from app.core.db import session_scope, worker_engine
from app.core.logs import configure_logging
from app.jobs import tasks
from app.jobs.queue import app


def conninfo() -> str:
    s = get_settings()
    url = s.worker_database_url.get_secret_value() or s.database_url.get_secret_value()
    return url.replace("postgresql+psycopg://", "postgresql://", 1)


def main() -> None:
    configure_logging()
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
    main()
