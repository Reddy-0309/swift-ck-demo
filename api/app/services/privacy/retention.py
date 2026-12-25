"""How long things are kept. A dry run counts, a second person agrees, the worker deletes.

After the first agreed run of a period, later runs of the same length start by themselves.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta

from app.core import audit
from app.core.db import TenantSession
from app.core.errors import Conflict, Forbidden, Invalid, NotFound
from app.core.principal import Principal
from app.core.security import utcnow
from app.jobs.queue import enqueue
from app.models import Purge, RetentionSetting
from app.repositories import identity, rows
from app.repositories import privacy as repo
from app.schemas import privacy as s
from app.services import auth
from app.services.privacy import erasing

#: Default, shortest and longest, in years. Logs must stay at least a year.
PERIODS = {
    "events": (2, 1, 2),
    "security": (1, 1, 3),
    "usage": (7, 7, 10),
    "people": (7, 1, 10),
    "complaints": (3, 1, 7),
    "enquiries": (3, 1, 3),
}
REPEAT = timedelta(days=30)


def _years(db: TenantSession, category: str) -> int:
    row = repo.periods(db).get(category)
    return row.years if row else PERIODS[category][0]


def _ago(now: datetime, years: int) -> datetime:
    try:
        return now.replace(year=now.year - years)
    except ValueError:  # 29 February
        return now.replace(year=now.year - years, day=28)


def shown(db: TenantSession, who: Principal) -> s.RetentionOut:
    changed = repo.periods(db)
    return s.RetentionOut(
        held=repo.all_held(db),
        periods=[
            s.PeriodOut(
                category=c, default=default, shortest=low, longest=high,
                years=changed[c].years if c in changed else default,
                row_version=changed[c].row_version if c in changed else 0,
            )
            for c, (default, low, high) in PERIODS.items()
        ],
        runs=[
            s.PurgeOut(
                id=p.id, category=p.category, years=p.years, before=p.before, counts=p.counts,
                created_at=p.created_at, approved_at=p.approved_at, finished_at=p.finished_at,
                automatic=p.planned_by_ref == "",
                may_approve=not p.approved_at and p.planned_by_ref != who.actor_ref,
            )
            for p in repo.purges(db)
        ],
    )  # fmt: skip


def change(db: TenantSession, who: Principal, category: str, body: s.PeriodIn) -> None:
    _, low, high = PERIODS[category]
    if not low <= body.years <= high:
        raise Invalid(f"Choose from {low} to {high} years", code="outside_limits")
    row = repo.periods(db, lock=True).get(category)
    if (row.row_version if row else 0) != body.row_version:
        raise Conflict("Someone else changed this. Reload and try again.", code="stale")
    before = row.years if row else PERIODS[category][0]
    if row is None:
        row = RetentionSetting(tenant_id=db.tenant_id, category=category)
        db.add(row)
    row.years = body.years
    db.flush()
    audit.record(
        db, "retention.changed", entity_type="retention", entity_id=category,
        actor_ref=who.actor_ref, before=before, after=body.years,
    )  # fmt: skip


def _count(db: TenantSession, category: str, before: datetime) -> dict[str, int]:
    if category == "people":
        return {"users": len(repo.closed_before(db, before))}
    return repo.count_old(db, category, before)


def _plan(db: TenantSession, category: str, by_ref: str, approver: str | None) -> Purge:
    now, years = utcnow(), _years(db, category)
    before = _ago(now, years)
    row = Purge(
        id=uuid.uuid4(), tenant_id=db.tenant_id, category=category, years=years, before=before,
        counts=_count(db, category, before), planned_by_ref=by_ref, created_at=now,
        approved_by_ref=approver, approved_at=now if approver else None,
    )  # fmt: skip
    db.add(row)
    db.flush()
    audit.record(
        db, "retention.planned", entity_type="retention", entity_id=category, actor_ref=by_ref,
        years=years, count=sum(row.counts.values()),
    )  # fmt: skip
    return row


def _free(db: TenantSession) -> None:
    if repo.all_held(db):
        raise Conflict("A legal hold forbids this", code="legal_hold")


def plan(db: TenantSession, who: Principal, category: str) -> uuid.UUID:
    _free(db)
    return _plan(db, category, who.actor_ref, None).id


def approve(db: TenantSession, who: Principal, purge_id: uuid.UUID) -> None:
    row = rows.one(db, Purge, purge_id, lock=True)
    if row is None:
        raise NotFound("There is no such dry run")
    if row.approved_at:
        raise Conflict("This was already approved", code="already_answered")
    if row.planned_by_ref == who.actor_ref:
        raise Forbidden("Another person has to decide this", code="second_person")
    auth.require_recent(who)
    _free(db)
    if row.years != _years(db, row.category):
        raise Conflict("The period has changed. Make a new dry run.", code="stale")
    row.approved_by_ref, row.approved_at = who.actor_ref, utcnow()
    db.flush()
    audit.record(
        db, "retention.approved", entity_type="retention", entity_id=row.category,
        actor_ref=who.actor_ref, years=row.years,
    )  # fmt: skip
    enqueue(db, "retention.purge", purge_id=str(row.id))


# ---------------------------------------------------------------------------- worker


def due_people(db: TenantSession, purge_id: uuid.UUID) -> list[uuid.UUID]:
    row = rows.one(db, Purge, purge_id)
    if row is None or row.finished_at or row.category != "people" or repo.all_held(db):
        return []
    return list(repo.closed_before(db, row.before))


def erase_person(db: TenantSession, user_id: uuid.UUID) -> bool:
    """One transaction each: a run over many people can stop half-way and go on later."""
    user = identity.user(db, user_id, lock=True)
    if user is None or user.status != "deactivated" or repo.held(db, user.id):
        return False
    erasing.erase(db, user, by_ref="", cause="retention")
    return True


def finish(db: TenantSession, purge_id: uuid.UUID, people: int) -> None:
    row = rows.one(db, Purge, purge_id, lock=True)
    if row is None or row.finished_at or not row.approved_at or repo.all_held(db):
        return
    row.counts = (
        {"users": people}
        if row.category == "people"
        else repo.delete_old(db, row.category, row.before)
    )
    row.finished_at = utcnow()
    db.flush()
    audit.record(
        db, "retention.purged", entity_type="retention", entity_id=row.category,
        actor_ref=row.approved_by_ref or "", years=row.years, count=sum(row.counts.values()),
    )  # fmt: skip


def repeat(db: TenantSession) -> None:
    """Hourly: every 30 days, the runs that a person agreed to before. Also waits out a hold."""
    if repo.all_held(db):
        return
    now, found = utcnow(), repo.purges(db)
    for category in PERIODS:
        runs = [p for p in found if p.category == category]
        stuck = [
            p for p in runs
            if p.approved_at and not p.finished_at and p.approved_at < now - timedelta(hours=2)
        ]  # fmt: skip
        if stuck:
            enqueue(db, "retention.purge", purge_id=str(stuck[0].id))
            continue
        last = next((p for p in runs if p.finished_at), None)
        if last and last.years == _years(db, category) and last.created_at < now - REPEAT:
            made = _plan(db, category, "", last.approved_by_ref)
            enqueue(db, "retention.purge", purge_id=str(made.id))
