"""Quarterly reports as files: on request, and by themselves when a quarter ends."""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from datetime import datetime, timedelta

from app.adapters.storage import private_storage
from app.core import audit
from app.core.capabilities import ROLE_CAPS, Cap, capabilities
from app.core.db import TenantSession
from app.core.errors import Invalid, NotFound
from app.core.principal import Principal
from app.core.security import utcnow
from app.jobs.queue import enqueue
from app.models import Report, User
from app.repositories import identity, rows
from app.repositories import impact as store
from app.schemas import impact as s
from app.schemas.localisation import FileOut
from app.services import mail
from app.services.impact import document, periods, reports

LATE = timedelta(hours=1)
#: A schedule that starts later than this waits for the next quarter.
SEND_WITHIN_DAYS = 14


def contents(db: TenantSession, quarter: str) -> document.Contents:
    org, period = identity.organisation(db), periods.period(db, quarter)
    assert org
    overview = reports.overview(db, quarter)
    return document.Contents(
        organisation=org.name, made_on=periods.today(db)[0], first=period.first, overview=overview,
        courses=[
            reports.course(db, c.id, quarter)
            for c in overview.courses if c.started != 0 or c.completed != 0
        ],
    )  # fmt: skip


def _state(r: Report) -> str:
    if r.finished_at:
        return "ready"
    return "late" if utcnow() - r.created_at > LATE else "waiting"


def listing(db: TenantSession) -> list[s.ReportOut]:
    return [
        s.ReportOut.model_validate(
            {
                "id": r.id, "quarter": r.quarter, "scheduled": r.scheduled, "state": _state(r),
                "size": r.size, "created_at": r.created_at,
            }
        )
        for r in store.reports(db)
    ]  # fmt: skip


def _new(db: TenantSession, quarter: str, by_ref: str, *, scheduled: bool) -> uuid.UUID | None:
    made = store.add_report(db, quarter, by_ref, scheduled=scheduled)
    if made is None:
        return None
    audit.record(
        db, "report.requested", entity_type="report", entity_id=str(made), actor_ref=by_ref,
        quarter=quarter,
    )  # fmt: skip
    enqueue(db, "report.make", report_id=str(made))
    return made


def request(db: TenantSession, who: Principal, quarter: str) -> uuid.UUID:
    periods.period(db, quarter)
    waiting = [
        r for r in store.reports(db)
        if r.quarter == quarter and not r.scheduled and _state(r) == "waiting"
    ]  # fmt: skip
    if waiting:
        return waiting[0].id
    made = _new(db, quarter, who.actor_ref, scheduled=False)
    assert made
    return made


def begin(db: TenantSession, report_id: uuid.UUID) -> document.Contents | None:
    row = rows.one(db, Report, report_id)
    return contents(db, row.quarter) if row and not row.finished_at else None


def finish(db: TenantSession, report_id: uuid.UUID, pdf: bytes) -> None:
    row = rows.one(db, Report, report_id, lock=True)
    if row is None or row.finished_at:
        return
    key = f"{db.tenant_id}/reports/{row.id}.pdf"
    private_storage().put(key, pdf, "application/pdf")
    row.object_key, row.size, row.finished_at = key, len(pdf), utcnow()
    db.flush()
    audit.record(
        db, "report.made", entity_type="report", entity_id=str(row.id), actor_ref="",
        quarter=row.quarter,
    )  # fmt: skip
    if row.scheduled:
        org = identity.organisation(db)
        assert org
        for user in _able(store.readers(db)):
            if user.email:
                mail.queue(
                    db, to=user.email, template="report_ready", org=org,
                    path="/impact?view=reports", name=user.display_name,
                    quarter=f"quarter {row.quarter[-1]}, {row.quarter[:4]}",
                )  # fmt: skip


def link(db: TenantSession, who: Principal, report_id: uuid.UUID) -> str:
    row = rows.one(db, Report, report_id)
    if row is None or row.object_key is None:
        raise NotFound("This report is not ready", code="not_found")
    audit.record(
        db, "report.downloaded", entity_type="report", entity_id=str(row.id),
        actor_ref=who.actor_ref, quarter=row.quarter,
    )  # fmt: skip
    return private_storage().presign_download(row.object_key, f"training-report-{row.quarter}.pdf")


def table(db: TenantSession, who: Principal, quarter: str) -> FileOut:
    found = contents(db, quarter)
    audit.record(
        db, "report.exported", entity_type="quarter", entity_id=quarter, actor_ref=who.actor_ref,
        quarter=quarter,
    )  # fmt: skip
    return FileOut(filename=f"training-figures-{quarter}.csv", text=document.table(found))


# ---------------------------------------------------------------------------- the schedule


def _able(users: Iterable[User]) -> list[User]:
    """Somebody who lost the right to see reports gets no more messages about them."""
    return [
        u for u in users
        if u.status == "active" and Cap.REPORT_EXPORT in capabilities(u.roles)
    ]  # fmt: skip


def reader_list(db: TenantSession) -> list[s.ReportReaderOut]:
    chosen = {u.id for u in store.readers(db)}
    roles = [r for r, caps in ROLE_CAPS.items() if Cap.REPORT_EXPORT in caps]
    able = {u.id: u for r in roles for u in _able(identity.with_role(db, r))}
    return [
        s.ReportReaderOut(user_id=u.id, name=u.display_name, chosen=u.id in chosen)
        for u in sorted(able.values(), key=lambda u: (u.display_name.casefold(), u.id))
    ]


def choose_readers(db: TenantSession, who: Principal, user_ids: list[uuid.UUID]) -> None:
    wanted = set(user_ids)
    if not wanted <= {r.user_id for r in reader_list(db)}:
        raise Invalid("Choose people who may see reports", code="not_a_reader")
    store.set_readers(db, wanted)
    audit.record(
        db, "report.readers_changed", entity_type="organisation", entity_id=db.tenant_id,
        actor_ref=who.actor_ref, count=len(wanted),
    )  # fmt: skip


def make_due(db: TenantSession, now: datetime | None = None) -> bool:
    """Worker, hourly: the report of the quarter that just ended, once, if somebody waits for it."""
    org = identity.organisation(db)
    if org is None or not org.active or not store.readers(db):
        return False
    day = periods.today(db, now)[0]
    begun = periods.first_of(periods.name_of(day))
    if (day - begun).days >= SEND_WITHIN_DAYS:
        return False
    return _new(db, periods.name_of(periods.before(begun)), "", scheduled=True) is not None
