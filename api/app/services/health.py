from __future__ import annotations

from datetime import timedelta

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.adapters.storage import private_storage
from app.core.db import session_scope
from app.core.security import utcnow
from app.repositories import ops


def checks() -> dict[str, bool]:
    out = {"database": False, "worker": False, "storage": private_storage().ready()}
    try:
        with session_scope("") as db:
            db.execute(text("SELECT 1 FROM core.worker_heartbeats LIMIT 1"))
            out["database"] = True
            beat = ops.heartbeat(db, "main")
            out["worker"] = bool(beat and utcnow() - beat < timedelta(minutes=3))
    except SQLAlchemyError:
        pass
    return out
