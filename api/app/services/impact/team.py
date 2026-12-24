"""What a manager sees and does. Their team is the learners of the groups that they lead."""

from __future__ import annotations

import uuid
from collections import Counter
from datetime import datetime, timedelta

from app.core import audit
from app.core.db import TenantSession
from app.core.errors import Conflict, Forbidden, Invalid, NotFound
from app.core.principal import Principal
from app.core.security import utcnow
from app.models import Checklist, Enrolment, Nudge, Observation, User
from app.repositories import identity
from app.repositories import impact as store
from app.repositories import learn as repo
from app.schemas import impact as s
from app.services import mail
from app.services.impact import periods
from app.services.impact.surveys import keyed
from app.services.learn import courses

#: Without any work on a course for this long, somebody may need help.
QUIET = timedelta(days=14)
FAILURES = 3
NUDGE_AGAIN = timedelta(days=7)

# ---------------------------------------------------------------------------- checklists


def _list(c: Checklist) -> s.ChecklistOut:
    return s.ChecklistOut(
        id=c.id, title=c.title, language=c.language, course_id=c.course_id,
        items=[s.ChecklistPart(**i) for i in c.items], row_version=c.row_version,
    )  # fmt: skip


def checklists(db: TenantSession) -> list[s.ChecklistOut]:
    return [_list(c) for c in store.checklists(db)]


def _checklist(db: TenantSession, checklist_id: uuid.UUID, *, lock: bool = False) -> Checklist:
    row = store.one(db, Checklist, checklist_id, lock=lock)
    if row is None or row.archived_at:
        raise NotFound("Checklist not found")
    return row


def save_checklist(
    db: TenantSession, actor: Principal, body: s.ChecklistIn, checklist_id: uuid.UUID | None = None
) -> uuid.UUID:
    if body.course_id:
        courses.get(db, body.course_id)
    if checklist_id is None:
        row = Checklist(id=uuid.uuid4(), tenant_id=db.tenant_id, items=[])
        db.add(row)
    else:
        row = _checklist(db, checklist_id, lock=True)
        if isinstance(body, s.ChecklistChange) and row.row_version != body.row_version:
            raise Conflict("Someone else changed this. Reload and try again.", code="stale")
    row.title, row.language, row.course_id = body.title, body.language, body.course_id
    row.items = keyed(row.items, body.items)
    db.flush()
    audit.record(
        db, "checklist.changed", entity_type="checklist", entity_id=str(row.id),
        actor_ref=actor.actor_ref, items=len(row.items),
    )  # fmt: skip
    return row.id


def archive_checklist(db: TenantSession, actor: Principal, checklist_id: uuid.UUID) -> None:
    _checklist(db, checklist_id, lock=True).archived_at = utcnow()
    audit.record(
        db, "checklist.archived", entity_type="checklist", entity_id=str(checklist_id),
        actor_ref=actor.actor_ref,
    )  # fmt: skip


# ---------------------------------------------------------------------------- the team


def _people(db: TenantSession, who: Principal) -> dict[uuid.UUID, User]:
    """Grown-ups with an account in use. Nothing about behaviour is shown for others."""
    found = repo.people(db, repo.learners_of(db, who.user_id))
    return {k: u for k, u in found.items() if u.status == "active" and not u.is_minor}


def _signs(
    e: Enrolment, last: datetime | None, tries: int, used_up: bool, today: datetime, late: bool
) -> list[s.Sign]:
    out: list[s.Sign] = ["overdue"] if late else []
    if e.started_at is None:
        if today - e.created_at >= QUIET:
            out.append("not_started")
    elif today - (last or e.started_at) >= QUIET:
        out.append("quiet")
    if used_up:
        out.append("no_attempts")
    elif tries >= FAILURES:
        out.append("failing")
    return out


def team(db: TenantSession, who: Principal) -> list[s.Teammate]:
    people = _people(db, who)
    open_ = store.unfinished(db, people)
    ids = [e.id for e in open_]
    live = {v.course_id: v for v in repo.versions(db, {e.course_id for e in open_}, "published")}
    active, nudged = repo.last_activity(db, ids), store.nudges(db, ids)
    versions = {e.version_id for e in open_ if e.version_id}
    limits = {
        (x.version_id, x.key): x.body.get("attempts", 0)
        for x in repo.steps(db, versions)
        if x.kind == "quiz"
    }
    round_ = {e.id: e for e in open_}
    tries: Counter[uuid.UUID] = Counter()
    used_up = set()
    for enrolment_id, key, n in store.failures(db, ids):
        tries[enrolment_id] = max(tries[enrolment_id], n)
        taken = round_[enrolment_id].version_id
        limit = limits.get((taken, key), 0) if taken else 0
        if limit and n >= limit:
            used_up.add(enrolment_id)
    now, day = utcnow(), periods.today(db)[0]
    stuck: dict[uuid.UUID, list[s.StuckCourse]] = {}
    for e in open_:
        # A course that is no longer offered stops nobody.
        if not (version := live.get(e.course_id)):
            continue
        late = e.due_on is not None and e.due_on < day
        signs = _signs(e, active.get(e.id), tries[e.id], e.id in used_up, now, late)
        if signs:
            stuck.setdefault(e.user_id, []).append(
                s.StuckCourse(
                    enrolment_id=e.id, title=version.title, language=version.language,
                    due_on=e.due_on, last_active_at=active.get(e.id), signs=signs,
                    nudged_at=nudged.get(e.id),
                )
            )  # fmt: skip
    seen = store.observation_counts(db, people)
    out = [
        s.Teammate(
            user_id=u.id, name=u.display_name, work_role=u.work_role,
            stuck=sorted(stuck.get(u.id, []), key=lambda c: c.title.casefold()),
            observations=seen.get(u.id, 0),
        )
        for u in people.values()
    ]  # fmt: skip
    return sorted(out, key=lambda t: (not t.stuck, t.name.casefold()))


def nudge(db: TenantSession, who: Principal, enrolment_id: uuid.UUID) -> None:
    """The person sees it on their course page, and gets a mail if they have an address."""
    e = store.one(db, Enrolment, enrolment_id, lock=True)
    person = _people(db, who).get(e.user_id) if e else None
    if e is None or person is None or e.completed_at or e.removed_at or e.replaced_at:
        raise NotFound("Not found")
    now = utcnow()
    last = store.nudges(db, [e.id]).get(e.id)
    if last and now - last < NUDGE_AGAIN:
        raise Conflict("You already asked them this week", code="nudged_already")
    db.add(
        Nudge(id=uuid.uuid4(), tenant_id=db.tenant_id, enrolment_id=e.id, by_ref=who.actor_ref,
              at=now)
    )  # fmt: skip
    audit.record(
        db, "learner.nudged", entity_type="enrolment", entity_id=str(e.id),
        actor_ref=who.actor_ref, course_id=str(e.course_id),
    )  # fmt: skip
    org, live = identity.organisation(db), courses.published(db, e.course_id)
    if person.email and org and live:
        mail.queue(
            db, to=person.email, template="nudge", org=org, path=f"/learn/{e.course_id}",
            name=person.display_name, course=live.title,
        )  # fmt: skip
    db.flush()


def last_nudge(db: TenantSession, enrolment_id: uuid.UUID) -> datetime | None:
    return store.nudges(db, [enrolment_id]).get(enrolment_id)


# ---------------------------------------------------------------------------- observations


def _member(db: TenantSession, who: Principal, user_id: uuid.UUID) -> User:
    person = _people(db, who).get(user_id)
    if person is None:
        raise Forbidden("This person is not in your team", code="not_your_team")
    return person


def observe(db: TenantSession, who: Principal, body: s.ObservationIn) -> uuid.UUID:
    person = _member(db, who, body.user_id)
    checklist = _checklist(db, body.checklist_id)
    today = periods.today(db)[0]
    if not today - timedelta(days=30) <= body.day <= today:
        raise Invalid("Choose a day in the last 30 days", code="bad_day")
    if set(body.results) != {i["key"] for i in checklist.items}:
        raise Conflict("The checklist changed. Reload it and try again.", code="checklist_changed")
    row = Observation(
        id=uuid.uuid4(), tenant_id=db.tenant_id, checklist_id=checklist.id, user_id=person.id,
        subject_ref=str(person.actor_ref), observer_ref=who.actor_ref, day=body.day,
        results=dict(body.results), note=body.note, created_at=utcnow(),
    )  # fmt: skip
    db.add(row)
    db.flush()
    audit.record(
        db, "observation.recorded", entity_type="observation", entity_id=str(row.id),
        actor_ref=who.actor_ref, checklist_id=str(checklist.id),
    )  # fmt: skip
    return row.id


def observations(db: TenantSession, who: Principal, user_id: uuid.UUID) -> list[s.ObservationOut]:
    rows = store.observations_of(db, _member(db, who, user_id).id)
    lists = store.some(db, Checklist, {r.checklist_id for r in rows})
    return [
        s.ObservationOut(
            id=r.id, checklist=lists[r.checklist_id].title,
            language=lists[r.checklist_id].language, day=r.day,
            yes=sum(v == "yes" for v in r.results.values()),
            no=sum(v == "no" for v in r.results.values()),
            note=r.note, mine=r.observer_ref == who.actor_ref,
        )
        for r in rows
    ]  # fmt: skip
