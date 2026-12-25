"""Request limits shared by every API process, held in PostgreSQL.

Each check commits in its own short transaction, so a rejected request still counts.
"""

from __future__ import annotations

import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert

from app.core.db import session_scope
from app.core.errors import TooManyRequests, Unauthenticated
from app.core.security import sha256_hex, utcnow
from app.models import LoginThrottle

FREE_ATTEMPTS = 5
MAX_LOCK = timedelta(minutes=60)


@dataclass(frozen=True)
class Limit:
    name: str
    count: int
    seconds: int


#: A whole shift signs in within minutes, from one address. Only wrong attempts are counted tightly.
SIGN_IN_IP = Limit("signin-ip", 300, 60)
SIGN_IN_WRONG = Limit("signin-wrong", 30, 60)
REFRESH_IP = Limit("refresh-ip", 1200, 60)
CODE_IP = Limit("code-ip", 20, 60)
FORGOT_LOGIN = Limit("forgot", 3, 3600)
RESOLVE_USER = Limit("resolve", 60, 60)
#: A first copy of 1,000 guides takes 50 requests.
FIELD = Limit("field", 120, 60)
RESOLVE_HOST = Limit("host", 600, 60)
HOST_IP = Limit("host-ip", 60, 60)  # only requests with a wrong key count
UPLOADS = Limit("upload", 10, 3600)
#: Small pictures. Somebody who tests all day adds many.
PICTURES = Limit("picture", 60, 3600)
MESSAGES = Limit("message", 60, 3600)
PAST_WORK = Limit("past-work", 60, 60)
IMPORTS = Limit("import", 10, 3600)
LAUNCHES = Limit("launch", 60, 3600)
SSO_IP = Limit("sso-ip", 240, 60)
#: A whole class opens a course at once, often from one address.
LAUNCH_IP = Limit("lti-ip", 240, 60)
SCIM = Limit("scim", 1200, 60)
#: Everybody in one office opens the sign-in page from one address.
PORTAL_IP = Limit("portal-ip", 240, 60)
VERIFY_IP = Limit("verify-ip", 20, 60)
QUESTIONS = Limit("questions", 10, 3600)
COMPLAINT_IP = Limit("complaint-ip", 20, 60)
COMPLAINT_MAIL = Limit("complaint-mail", 6, 3600)
CHECK_IN = Limit("check-in", 10, 60)

_HIT = text(
    "INSERT INTO core.rate_limit_buckets AS b (key, slot, count, expires_at) "
    "VALUES (:key, :w, 1, :exp) ON CONFLICT (key, slot) DO UPDATE SET count = b.count + 1 "
    "RETURNING count"
)
_COUNT = text("SELECT count FROM core.rate_limit_buckets WHERE key = :key AND slot = :w")


@contextmanager
def wrong(limit: Limit, subject: str) -> Iterator[None]:
    """Counts only refused attempts, and lets nobody try who has used them up."""
    _count(limit, subject, add=False)
    try:
        yield
    except Unauthenticated:
        _count(limit, subject)
        raise


def hit(limit: Limit, subject: str) -> None:
    _count(limit, subject)


def _count(limit: Limit, subject: str, *, add: bool = True) -> None:
    """Sliding window: this window's count plus the part of the last one still in range."""
    now = time.time()
    slot, into = int(now // limit.seconds), (now % limit.seconds) / limit.seconds
    key = f"{limit.name}:{sha256_hex(subject)}"[:80]
    with session_scope("") as db:
        previous = db.scalar(_COUNT, {"key": key, "w": slot - 1}) or 0
        if add:
            expires = utcnow() + timedelta(seconds=2 * limit.seconds)
            current = db.scalar(_HIT, {"key": key, "w": slot, "exp": expires}) or 0
        else:
            current = (db.scalar(_COUNT, {"key": key, "w": slot}) or 0) + 1
    if previous * (1 - into) + current > limit.count:
        raise TooManyRequests(
            "Too many requests. Try again shortly.",
            retry_after=int(limit.seconds * (1 - into)) + 1,
        )


def _key(*parts: str) -> str:
    return sha256_hex("\x1f".join(p.strip().lower() for p in parts))


def reserve_attempt(*parts: str, now: datetime | None = None) -> None:
    """Count an attempt *before* checking the secret, so parallel guesses cannot slip past.

    The fifth failure in a row locks for a minute, and each one after that doubles the lock.
    """
    now, key = now or utcnow(), _key(*parts)
    with session_scope("") as db:
        db.execute(
            insert(LoginThrottle)
            .values(key=key, failures=0, last_failure_at=now)
            # Locks the row. "Do nothing" would not, and a success elsewhere could delete it here.
            .on_conflict_do_update(index_elements=["key"], set_={"key": key})
        )
        row = db.scalars(
            select(LoginThrottle).where(LoginThrottle.key == key).with_for_update()
        ).one()
        if row.locked_until and row.locked_until > now:
            wait = int((row.locked_until - now).total_seconds()) + 1
            raise TooManyRequests("Too many attempts. Try again later.", retry_after=wait)
        memory = timedelta(hours=24) if row.failures >= FREE_ATTEMPTS else timedelta(minutes=15)
        row.failures = 1 if row.last_failure_at < now - memory else row.failures + 1
        row.last_failure_at = now
        over = row.failures - FREE_ATTEMPTS
        row.locked_until = (
            now + min(MAX_LOCK, timedelta(minutes=2 ** min(over, 10))) if over >= 0 else None
        )


def clear_attempts(*parts: str) -> None:
    with session_scope("") as db:
        db.execute(text("DELETE FROM core.login_throttles WHERE key = :key"), {"key": _key(*parts)})


def sweep() -> None:
    """Run by the worker with its own engine; removes rows that no longer matter."""
    from app.core.db import worker_engine

    now = utcnow()
    with session_scope("", worker_engine()) as db:
        db.execute(text("DELETE FROM core.rate_limit_buckets WHERE expires_at < :n"), {"n": now})
        db.execute(
            text("DELETE FROM core.login_throttles WHERE last_failure_at < :n"),
            {"n": now - timedelta(days=2)},
        )
