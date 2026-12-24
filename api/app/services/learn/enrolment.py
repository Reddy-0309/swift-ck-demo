"""Who is on which course: by themselves, staff, groups, paths, rules or an import."""

from __future__ import annotations

import csv
import io
import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from app.core import audit
from app.core.db import TenantSession
from app.core.errors import Conflict, Invalid, NotFound
from app.core.principal import Principal
from app.core.security import utcnow
from app.jobs.queue import enqueue
from app.models import (
    AttemptFlag,
    Course,
    Enrolment,
    EnrolmentRule,
    Group,
    GroupMember,
    LearningPath,
    User,
)
from app.repositories import awards, external, identity
from app.repositories import learn as repo
from app.schemas import learn as s
from app.services import limits, mail
from app.services.learn import courses, graph, progress, training

MAX_ROWS = 5000


def _event(
    db: TenantSession, action: str, ref: str | None, entity: str, id_: uuid.UUID | str, **d: Any
) -> None:
    audit.record(db, action, entity_type=entity, entity_id=str(id_), actor_ref=ref, **d)


# -------------------------------------------------------------------------- one person


def enrol(
    db: TenantSession,
    user_id: uuid.UUID,
    course_id: uuid.UUID,
    *,
    source: str,
    due_on: date | None = None,
    actor_ref: str | None = None,
) -> bool:
    """True if the person is newly on the course.

    Automation never brings back somebody whom staff removed. A person or staff can.
    """
    row = {"user_id": user_id, "course_id": course_id, "source": source, "due_on": due_on}
    added = repo.add_enrolment(db, row)
    due = due_on.isoformat() if due_on else None
    if added is None:
        old = repo.enrolment(db, user_id, course_id, lock=True)
        assert old is not None
        if old.removed_at is None or source in ("rule", "path", "lti"):
            return False
        old.removed_at, old.source, old.due_on = None, source, due_on
        added = old.id
    _event(
        db, "enrolment.added", actor_ref, "enrolment", added,
        course_id=str(course_id), source=source, due=due,
    )  # fmt: skip
    return True


def _learners(db: TenantSession, ids: Iterable[uuid.UUID]) -> list[User]:
    wanted = set(ids)
    found = repo.people(db, wanted)
    if len(found) != len(wanted):
        raise NotFound("Person not found")
    return [u for u in found.values() if u.status != "suspended"]


def open_course(db: TenantSession, course_id: uuid.UUID) -> Course:
    course = courses.get(db, course_id)
    if course.archived_at or courses.published(db, course.id) is None:
        raise Conflict("Publish the course first", code="course_not_published")
    return course


def _chosen(
    db: TenantSession, user_ids: list[uuid.UUID], group_ids: list[uuid.UUID]
) -> dict[uuid.UUID, str]:
    """Each person once, with how they were chosen."""
    for g in group_ids:
        get_group(db, g)
    out = {m.user_id: "group" for m in repo.members(db, group_ids) if not m.teaches}
    out |= {u: "staff" for u in user_ids}
    return {u.id: out[u.id] for u in _learners(db, out)}


def enrol_many(
    db: TenantSession, actor: Principal, course_id: uuid.UUID, body: s.EnrolIn
) -> s.EnrolledOut:
    open_course(db, course_id)
    people = _chosen(db, body.user_ids, body.group_ids)
    added = sum(
        enrol(
            db, u, course_id, source=how, due_on=body.due_on, actor_ref=actor.actor_ref
        )
        for u, how in people.items()
    )  # fmt: skip
    return s.EnrolledOut(added=added, unchanged=len(people) - added)


def get(db: TenantSession, enrolment_id: uuid.UUID, *, lock: bool = False) -> Enrolment:
    row = repo.one(db, Enrolment, enrolment_id, lock=lock)
    if row is None or row.removed_at:
        raise NotFound("Enrolment not found")
    return row


def remove(db: TenantSession, actor: Principal, enrolment_id: uuid.UUID) -> None:
    row = get(db, enrolment_id, lock=True)
    if row.completed_at:
        raise Conflict("This person has finished the course", code="already_finished")
    row.removed_at = utcnow()
    for a in repo.attempts(db, row.id):
        repo.end_launches(db, utcnow(), attempt_id=a.id)
    training.release(db, actor, row.user_id, row.course_id)
    _event(
        db, "enrolment.removed", actor.actor_ref, "enrolment", row.id, course_id=str(row.course_id)
    )


def renew(
    db: TenantSession, row: Enrolment, *, due_on: date | None = None, actor_ref: str | None
) -> None:
    """Take a finished course again, from its newest version. Call with the enrolment locked."""
    if not row.completed_at:
        raise Conflict("This person has not finished the course", code="not_finished")
    if courses.published(db, row.course_id) is None:
        raise Conflict("Publish the course first", code="course_not_published")
    row.replaced_at = utcnow()
    db.flush()
    enrol(db, row.user_id, row.course_id, source="renewal", due_on=due_on, actor_ref=actor_ref)


def renew_due(db: TenantSession) -> int:
    """Worker, hourly: open the course again before a certificate ends."""
    live = {v.course_id for v in repo.versions(db, None, "published")}
    found = [(c, e) for c, e in awards.ending(db, today(db)) if c.course_id in live]
    for certificate, old in found:
        row = repo.one(db, Enrolment, old.id, lock=True)
        if row and row.replaced_at is None:
            renew(db, row, due_on=certificate.expires_on, actor_ref=None)
    return len(found)


def set_due(
    db: TenantSession, actor: Principal, enrolment_id: uuid.UUID, due_on: date | None
) -> None:
    row = get(db, enrolment_id, lock=True)
    row.due_on = due_on
    due = due_on.isoformat() if due_on else None
    _event(
        db, "enrolment.changed", actor.actor_ref, "enrolment", row.id,
        course_id=str(row.course_id), due=due,
    )  # fmt: skip


def move_to_newest(db: TenantSession, actor: Principal, course_id: uuid.UUID) -> int:
    """Everybody who has started and not finished. Finished steps count by their key."""
    version = courses.published(db, course_id)
    if version is None:
        raise Conflict("Publish the course first", code="course_not_published")
    moved = 0
    for e in repo.enrolments(db, course_id=course_id):
        if e.version_id in (None, version.id) or e.completed_at:
            continue
        row = repo.one(db, Enrolment, e.id, lock=True)
        assert row is not None
        row.version_id = version.id
        _event(
            db, "enrolment.moved", actor.actor_ref, "enrolment", row.id,
            course_id=str(course_id), number=version.number,
        )  # fmt: skip
        progress.count(db, row)
        moved += 1
    return moved


# ---------------------------------------------------------------------------- the staff list


def roster(db: TenantSession, course_id: uuid.UUID) -> list[s.LearnerRow]:
    courses.get(db, course_id)
    rows = repo.enrolments(db, course_id=course_id)
    ids = [e.id for e in rows]
    users = repo.people(db, [e.user_id for e in rows])
    versions = {v.id: v for v in repo.versions(db, [course_id])}
    live = next((v for v in versions.values() if v.state == "published"), None)
    steps: dict[uuid.UUID, list[uuid.UUID]] = {}
    for x in repo.steps(db, versions):
        if x.required:
            steps.setdefault(x.version_id, []).append(x.key)
    done, active = repo.progress(db, ids), repo.last_activity(db, ids)
    flags: dict[uuid.UUID, list[s.FlagOut]] = {}
    for f, enrolment_id, title in repo.flags(db, course_id):
        flags.setdefault(enrolment_id, []).append(
            s.FlagOut(id=f.id, code=f.code, step=title, at=f.at)
        )
    out = []
    for e in rows:
        version = versions.get(e.version_id) if e.version_id else None
        shown = version or live
        keys = steps.get(shown.id, []) if shown else []
        finished = progress.done_keys(done.get(e.id, {}))
        out.append(
            s.LearnerRow(
                enrolment_id=e.id,
                name=users[e.user_id].display_name,
                login_id=users[e.user_id].login_id,
                source=e.source,
                version=version.number if version else None,
                steps=len(keys),
                steps_done=len(finished & set(keys)),
                due_on=e.due_on,
                last_active_at=active.get(e.id),
                completed_at=e.completed_at,
                flags=flags.get(e.id, []),
            )
        )
    return sorted(out, key=lambda r: r.name.casefold())


def review_flag(db: TenantSession, actor: Principal, flag_id: uuid.UUID) -> None:
    row = repo.one(db, AttemptFlag, flag_id, lock=True)
    if row is None:
        raise NotFound("Flag not found")
    if row.reviewed_at is None:
        row.reviewed_at, row.reviewed_by_ref = utcnow(), actor.actor_ref
        _event(db, "flag.reviewed", actor.actor_ref, "attempt", row.attempt_id, code=row.code)


# ---------------------------------------------------------------------------- groups


def get_group(db: TenantSession, group_id: uuid.UUID, *, lock: bool = False) -> Group:
    row = repo.one(db, Group, group_id, lock=lock)
    if row is None:
        raise NotFound("Group not found")
    return row


def groups(db: TenantSession) -> list[s.GroupOut]:
    members: dict[uuid.UUID, list[GroupMember]] = {}
    for m in repo.members(db):
        members.setdefault(m.group_id, []).append(m)
    kept = external.kept_groups(db)
    return sorted(
        (
            s.GroupOut(
                id=g.id,
                name=g.name,
                member_ids=[m.user_id for m in members.get(g.id, []) if not m.teaches],
                teacher_ids=[m.user_id for m in members.get(g.id, []) if m.teaches],
                kept=g.id in kept,
                row_version=g.row_version,
            )
            for g in repo.every(db, Group)
        ),
        key=lambda g: g.name.casefold(),
    )


def directory(db: TenantSession) -> list[s.PersonOut]:
    """Names to choose from. ``teaches`` marks people who may grade."""
    rows, _ = identity.users(db, search="", status=None, limit=5000, offset=0)
    return [
        s.PersonOut(
            id=u.id, name=u.display_name, login_id=u.login_id, teaches="instructor" in u.roles
        )
        for u in rows
        if u.status != "suspended"
    ]


def save_group(
    db: TenantSession, actor: Principal, group_id: uuid.UUID | None, body: s.GroupIn
) -> uuid.UUID:
    taken = repo.group_by_name(db, body.name)
    if taken and taken.id != group_id:
        raise Conflict("Another group already has this name", code="name_taken")
    if group_id is None:
        group = Group(id=uuid.uuid4(), tenant_id=db.tenant_id, name=body.name)
        db.add(group)
        db.flush()
    else:
        group = get_group(db, group_id, lock=True)
        if group.row_version != body.row_version:
            raise Conflict("Someone else changed this. Reload and try again.", code="stale")
        if group.id in external.kept_groups(db):
            now = {m.user_id for m in repo.members(db, [group.id]) if not m.teaches}
            if body.name != group.name or set(body.member_ids) - set(body.teacher_ids) != now:
                raise Conflict("Your directory keeps this group", code="kept_by_directory")
        group.name, group.row_version = body.name, body.row_version + 1
    teachers = set(body.teacher_ids)
    learners = set(body.member_ids) - teachers
    if len(repo.people(db, teachers | learners)) != len(teachers | learners):
        raise NotFound("Person not found")
    rows = [
        GroupMember(tenant_id=db.tenant_id, group_id=group.id, user_id=u, teaches=u in teachers)
        for u in teachers | learners
    ]
    repo.replace_members(db, group.id, rows)
    _event(
        db, "group.changed", actor.actor_ref, "group", group.id,
        members=len(learners), teachers=len(teachers),
    )  # fmt: skip
    return group.id


def delete_group(db: TenantSession, actor: Principal, group_id: uuid.UUID) -> None:
    group = get_group(db, group_id, lock=True)
    if group.id in external.kept_groups(db):
        raise Conflict("Your directory keeps this group", code="kept_by_directory")
    db.delete(group)
    _event(db, "group.deleted", actor.actor_ref, "group", group_id)
    db.flush()


# ---------------------------------------------------------------------------- paths


def get_path(db: TenantSession, path_id: uuid.UUID, *, lock: bool = False) -> LearningPath:
    row = repo.one(db, LearningPath, path_id, lock=lock)
    if row is None:
        raise NotFound("Path not found")
    return row


def paths(db: TenantSession) -> list[s.PathOut]:
    order = repo.path_courses(db)
    counts: dict[uuid.UUID, int] = {}
    for m in repo.path_members(db):
        counts[m.path_id] = counts.get(m.path_id, 0) + 1
    return [
        s.PathOut(
            id=p.id, code=p.code, title=p.title, course_ids=order.get(p.id, []),
            members=counts.get(p.id, 0), row_version=p.row_version,
        )
        for p in repo.every(db, LearningPath)
    ]  # fmt: skip


def save_path(
    db: TenantSession, actor: Principal, path_id: uuid.UUID | None, body: s.PathIn
) -> uuid.UUID:
    graph.lock(db)
    taken = repo.paths_by_code(db, {body.code}).get(body.code)
    if (taken and taken.id != path_id) or repo.course_by_code(db, body.code):
        raise Conflict("Another course or path already uses this code", code="code_taken")
    if len(set(body.course_ids)) != len(body.course_ids):
        raise Invalid("A course can appear once in a path", code="duplicate_course")
    for c in body.course_ids:
        courses.get(db, c)
    if path_id is None:
        path = LearningPath(
            id=uuid.uuid4(), tenant_id=db.tenant_id, code=body.code, title=body.title
        )
        db.add(path)
        db.flush()
    else:
        path = get_path(db, path_id, lock=True)
        if path.row_version != body.row_version:
            raise Conflict("Someone else changed this. Reload and try again.", code="stale")
        path.code, path.title, path.row_version = body.code, body.title, body.row_version + 1
    repo.replace_path_courses(db, path.id, body.course_ids)
    graph.check(db)
    # People already on the path also get the courses that were just added.
    for m in repo.path_members(db, path_id=path.id):
        for c in body.course_ids:
            enrol(
                db, m.user_id, c, source="path", due_on=m.due_on, actor_ref=actor.actor_ref
            )  # fmt: skip
    _event(db, "path.changed", actor.actor_ref, "path", path.id, courses=len(body.course_ids))
    return path.id


def join_path(
    db: TenantSession,
    path_id: uuid.UUID,
    user_id: uuid.UUID,
    *,
    source: str,
    due_on: date | None,
    actor_ref: str | None,
) -> bool:
    joined = repo.join_path(db, path_id, user_id, due_on)
    if joined:
        _event(db, "path.joined", actor_ref, "path", path_id, source=source)
        for c in repo.path_courses(db, [path_id]).get(path_id, []):
            enrol(db, user_id, c, source="path", due_on=due_on, actor_ref=actor_ref)
    return joined


def enrol_on_path(
    db: TenantSession, actor: Principal, path_id: uuid.UUID, body: s.EnrolIn
) -> s.EnrolledOut:
    get_path(db, path_id)
    people = _chosen(db, body.user_ids, body.group_ids)
    added = sum(
        join_path(
            db, path_id, u, source=how, due_on=body.due_on, actor_ref=actor.actor_ref
        )
        for u, how in people.items()
    )  # fmt: skip
    return s.EnrolledOut(added=added, unchanged=len(people) - added)


# ---------------------------------------------------------------------------- standing rules


def today(db: TenantSession, now: datetime | None = None) -> date:
    """The calendar day where the organisation is."""
    org = identity.organisation(db)
    return (now or utcnow()).astimezone(ZoneInfo(org.timezone if org else "UTC")).date()


RULE_FIELDS = (
    "name", "active", "course_id", "path_id", "work_roles", "departments", "locations",
    "hired_from", "due_days",
)  # fmt: skip


def rules(db: TenantSession) -> Sequence[EnrolmentRule]:
    return repo.every(db, EnrolmentRule)


def rule_matches(db: TenantSession, body: s.RuleIn) -> s.RuleMatch:
    found = repo.matching_people(db, EnrolmentRule(**{k: getattr(body, k) for k in RULE_FIELDS}))
    return s.RuleMatch(people=len(found), names=[u.display_name for u in found[:20]])


def save_rule(
    db: TenantSession, actor: Principal, rule_id: uuid.UUID | None, body: s.RuleIn
) -> EnrolmentRule:
    if body.course_id:
        open_course(db, body.course_id)
    if body.path_id:
        get_path(db, body.path_id)
    if rule_id is None:
        rule = EnrolmentRule(
            id=uuid.uuid4(), tenant_id=db.tenant_id, created_by_ref=actor.actor_ref
        )
        db.add(rule)
    else:
        found = repo.one(db, EnrolmentRule, rule_id, lock=True)
        if found is None:
            raise NotFound("Rule not found")
        rule = found
        if rule.row_version != body.row_version:
            raise Conflict("Someone else changed this. Reload and try again.", code="stale")
        rule.row_version = body.row_version + 1
    for k in RULE_FIELDS:
        setattr(rule, k, getattr(body, k))
    db.flush()
    _event(
        db, "rule.changed", actor.actor_ref, "rule", rule.id,
        active=rule.active, target=str(rule.course_id or rule.path_id),
    )  # fmt: skip
    if rule.active:
        enqueue(db, "learn.rules")
    return rule


def delete_rule(db: TenantSession, actor: Principal, rule_id: uuid.UUID) -> None:
    rule = repo.one(db, EnrolmentRule, rule_id, lock=True)
    if rule is None:
        raise NotFound("Rule not found")
    db.delete(rule)
    _event(db, "rule.deleted", actor.actor_ref, "rule", rule_id)
    db.flush()


def run_rules(db: TenantSession, now: datetime | None = None) -> int:
    """Worker, hourly and after a change. Running it twice adds nobody twice."""
    day, added = today(db, now), 0
    live = {v.course_id for v in repo.versions(db, None, "published")}
    live -= {c.id for c in repo.every(db, Course, 10_000) if c.archived_at}
    for rule in repo.every(db, EnrolmentRule):
        if not rule.active or (rule.course_id and rule.course_id not in live):
            continue
        due = day + timedelta(days=rule.due_days) if rule.due_days else None
        for u in repo.matching_people(db, rule):
            if rule.course_id:
                added += enrol(db, u.id, rule.course_id, source="rule", due_on=due)
            elif rule.path_id:
                added += join_path(
                    db, rule.path_id, u.id, source="rule", due_on=due, actor_ref=None
                )
    return added


# ---------------------------------------------------------------------------- import


@dataclass
class _Row:
    number: int
    login: str
    code: str
    due_on: date | None


@dataclass
class _File:
    rows: list[_Row] = field(default_factory=list)
    problems: list[s.RowProblem] = field(default_factory=list)


def _read(text: str) -> _File:
    text = text.removeprefix("\ufeff")
    first = text.split("\n", 1)[0]
    reader = csv.reader(
        io.StringIO(text), delimiter=";" if first.count(";") > first.count(",") else ","
    )
    out = _File()
    try:
        header = [h.strip().lower() for h in next(reader)]
    except (StopIteration, csv.Error):
        raise Invalid("The file is empty", code="empty_file") from None
    if not {"login", "course"} <= set(header):
        raise Invalid("The first row must name the columns login and course", code="bad_header")
    at = {name: header.index(name) for name in ("login", "course", "due_on") if name in header}
    try:
        for cells in reader:
            number = reader.line_num
            values = {k: cells[i].strip() if i < len(cells) else "" for k, i in at.items()}
            if not any(values.values()):
                continue
            if len(out.rows) + len(out.problems) >= MAX_ROWS:
                raise Invalid(f"The limit is {MAX_ROWS} rows", code="too_many_rows")
            due = None
            if raw := values.get("due_on"):
                try:
                    due = date.fromisoformat(raw)
                except ValueError:
                    out.problems.append(s.RowProblem(row=number, code="bad_date", value=raw[:40]))
                    continue
            missing = [k for k in ("login", "course") if not values[k]]
            if missing:
                out.problems.append(s.RowProblem(row=number, code="missing", value=missing[0]))
                continue
            out.rows.append(_Row(number, values["login"], values["course"].upper(), due))
    except csv.Error:
        out.problems.append(s.RowProblem(row=reader.line_num, code="unreadable_row", value=""))
    return out


def import_csv(db: TenantSession, actor: Principal, text: str, *, dry_run: bool) -> s.ImportOut:
    """All rows or none: a file with one wrong row changes nothing."""
    limits.hit(limits.IMPORTS, str(actor.user_id))
    file = _read(text)
    codes = {r.code for r in file.rows}
    by_code, by_path = repo.courses_by_code(db, codes), repo.paths_by_code(db, codes)
    live = {v.course_id for v in repo.versions(db, [c.id for c in by_code.values()], "published")}
    users = repo.people_by_login(db, {r.login.lower() for r in file.rows})
    seen: set[tuple[uuid.UUID, str]] = set()
    good: list[tuple[_Row, User]] = []
    for r in file.rows:
        user, course = users.get(r.login.lower()), by_code.get(r.code)
        problem = None
        if user is None:
            problem = ("unknown_login", r.login)
        elif user.status == "suspended":
            problem = ("suspended", r.login)
        elif course is None and r.code not in by_path:
            problem = ("unknown_course", r.code)
        elif course and (course.archived_at or course.id not in live):
            problem = ("course_not_published", r.code)
        elif (user.id, r.code) in seen:
            problem = ("duplicate", r.login)
        if problem or user is None:
            code, value = problem or ("unknown_login", r.login)
            file.problems.append(s.RowProblem(row=r.number, code=code, value=value[:120]))
            continue
        seen.add((user.id, r.code))
        good.append((r, user))
    total = len(file.rows) + len([p for p in file.problems if p.code in ("bad_date", "missing")])
    out = s.ImportOut(
        rows=total, added=0, unchanged=0, applied=False,
        problems=sorted(file.problems, key=lambda p: p.row),
    )  # fmt: skip
    if out.problems and not dry_run:
        return out
    # A dry run does the real work in a nested transaction, so its numbers cannot be wrong.
    nested = db.begin_nested()
    queued = list(db.info.get("audit_queue", []))
    for r, user in good:
        if course := by_code.get(r.code):
            new = enrol(
                db, user.id, course.id, source="import", due_on=r.due_on, actor_ref=actor.actor_ref
            )
        else:
            new = join_path(
                db, by_path[r.code].id, user.id, source="import", due_on=r.due_on,
                actor_ref=actor.actor_ref,
            )  # fmt: skip
        out.added += new
        out.unchanged += not new
    if dry_run:
        nested.rollback()
        db.info["audit_queue"] = queued
        return out
    nested.commit()
    out.applied = True
    _event(
        db, "enrolment.imported", actor.actor_ref, "import", uuid.uuid4(),
        rows=out.rows, added=out.added,
    )  # fmt: skip
    return out


# ---------------------------------------------------------------------------- reminders

#: Reminders leave from eight in the morning until eight in the evening, where the client is.
FROM_HOUR, TO_HOUR = 8, 20


def reminder_kind(due_on: date, now: datetime, timezone: str) -> str | None:
    local = now.astimezone(ZoneInfo(timezone))
    if not FROM_HOUR <= local.hour < TO_HOUR:
        return None
    days = (due_on - local.date()).days
    if -14 <= days < 0:
        return "overdue"
    if days in (0, 1):
        return "day"
    return "week" if 2 <= days <= 7 else None


def remind(db: TenantSession, now: datetime | None = None) -> int:
    """Worker, hourly. Each reminder is written down in the transaction that queues its mail."""
    now = now or utcnow()
    org = identity.organisation(db)
    if org is None or not org.active:
        return 0
    day, sent = now.date(), 0
    titles: dict[uuid.UUID, str] = {}
    for e, user in repo.due_between(db, day - timedelta(days=16), day + timedelta(days=9)):
        assert e.due_on is not None
        kind = reminder_kind(e.due_on, now, org.timezone)
        if kind is None or not repo.note_reminder(db, e.id, kind, e.due_on, now):
            continue
        if e.course_id not in titles:
            live = courses.published(db, e.course_id)
            titles[e.course_id] = live.title if live else ""
        mail.queue(
            db, to=user.email or "", template="overdue" if kind == "overdue" else "due", org=org,
            path="/learn", name=user.display_name, course=titles[e.course_id],
            due=e.due_on.isoformat(),
        )  # fmt: skip
        sent += 1
    return sent
