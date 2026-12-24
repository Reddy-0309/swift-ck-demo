"""Metering. Nothing here stops a client's work: Swift is told when a plan runs out."""

from __future__ import annotations

from datetime import date, datetime

from app.adapters.storage import content_storage, private_storage
from app.core import audit
from app.core.config import SWIFT_TENANT
from app.core.db import TenantSession, tenant_scope
from app.core.errors import Conflict
from app.core.principal import Principal
from app.core.security import utcnow
from app.models.usage import SUMS, UsageLimit
from app.repositories import identity
from app.repositories import usage as repo
from app.services import mail

LEVELS = (80, 100)
WORDS = {
    "seats": "seats", "storage_gb": "GB of storage", "languages": "languages",
    "video_minutes": "video minutes", "ai_credits": "AI credits",
}  # fmt: skip


def bounds(day: date) -> tuple[date, date]:
    """The calendar month of a day: its first day, and the first day of the next month."""
    year, month = divmod(day.year * 12 + day.month, 12)
    return day.replace(day=1), date(year, month + 1, 1)


def level(amount: float, included: float | None) -> int:
    """0, 80 or 100: how much of the plan is used."""
    if not included:
        return 0
    return max((x for x in LEVELS if amount * 100 >= included * x), default=0)


def ai(db: TenantSession, tokens: int) -> None:
    """One credit is 1,000 tokens, read and written, as the model itself counts them."""
    if tokens:
        repo.add(db, utcnow().date(), "ai_credits", tokens / 1000)


def stored_bytes(tenant_id: str) -> int:
    """What is really in storage, not what the tables say."""
    return sum(s.used(f"{tenant_id}/") for s in (private_storage(), content_storage()))


def measure(db: TenantSession, now: datetime) -> None:
    today = now.date()
    repo.peak(db, today, "seats", repo.seats(db))
    repo.peak(db, today, "languages", repo.languages(db))
    if not repo.measured(db, today, "storage_gb"):
        repo.peak(db, today, "storage_gb", stored_bytes(db.tenant_id) / 1e9)


def storage_today(db: TenantSession, now: datetime) -> float:
    return repo.amount(db, now.date(), "storage_gb")


def warn(db: TenantSession, now: datetime) -> None:
    org = identity.organisation(db)
    limits = repo.limits(db)
    if org is None or not limits:
        return
    start, end = bounds(now.date())
    used = repo.month(db, start, end)
    for row in limits:
        total, top = used.get(row.meter, (0.0, 0.0))
        reached = level(total if row.meter in SUMS else top, row.included)
        new = [x for x in LEVELS if x <= reached and repo.alert(db, start, row.meter, x, now)]
        if not new:
            continue
        audit.record(
            db, "usage.warned", entity_type="organisation", entity_id=org.id, actor_ref=None,
            meter=row.meter, level=max(new),
        )  # fmt: skip
        with tenant_scope(db, SWIFT_TENANT):
            swift = identity.organisation(db)
            staff = [u for r in ("admin", "project_manager") for u in identity.with_role(db, r)]
            for address in sorted({u.email.lower() for u in staff if u.email}):
                if swift:
                    mail.queue(
                        db, to=address, template="usage", org=swift, path="/usage",
                        about=org.name, percent=max(new), what=WORDS[row.meter],
                    )  # fmt: skip


def set_limit(
    db: TenantSession, who: Principal, *, meter: str, included: float | None, version: int
) -> None:
    """In the client's own organisation. ``None`` takes the limit away."""
    identity.organisation(db, lock=True)
    row = repo.limit(db, meter)
    if (row.row_version if row else 0) != version:
        raise Conflict("Someone else changed this. Reload and try again.", code="stale")
    if included is None:
        if row:
            db.delete(row)
    elif row:
        row.included = included
    else:
        db.add(UsageLimit(tenant_id=db.tenant_id, meter=meter, included=included))
    db.flush()
    audit.record(
        db, "usage.limit_changed", entity_type="organisation", entity_id=db.tenant_id,
        actor_ref=who.actor_ref, meter=meter,
        included="none" if included is None else f"{included:.12g}",
    )  # fmt: skip
