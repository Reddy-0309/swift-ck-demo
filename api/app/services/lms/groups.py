"""Groups, learning paths and prerequisites."""

from __future__ import annotations

from typing import Any

from sqlalchemy import delete, func, or_, select
from sqlalchemy.orm import Session

from app.core.errors import InvalidState, NotFound, ValidationFailed
from app.models import (
    LmsAssignment,
    LmsCourse,
    LmsCourseStatus,
    LmsEnrolment,
    LmsGroup,
    LmsGroupMember,
    LmsPath,
    LmsPathCourse,
    User,
)
from app.services.lms import tracking

# --------------------------------------------------------------------------- groups


def group_in_tenant(db: Session, tenant_id: str, group_id: str) -> LmsGroup:
    g = db.get(LmsGroup, group_id)
    if g is None or g.tenant_id != tenant_id:
        raise NotFound("Group not found")
    return g


def member_ids(db: Session, group_id: str) -> list[str]:
    return list(
        db.scalars(select(LmsGroupMember.user_id).where(LmsGroupMember.group_id == group_id))
    )


def add_members(db: Session, group: LmsGroup, user_ids: list[str]) -> int:
    users = db.scalars(
        select(User).where(User.id.in_(user_ids), User.tenant_id == group.tenant_id, User.active)
    ).all()
    if len(users) != len(set(user_ids)):
        raise ValidationFailed("Some people are not in this organisation")
    have = set(member_ids(db, group.id))
    added = 0
    for u in users:
        if u.id in have:
            continue
        db.add(LmsGroupMember(tenant_id=group.tenant_id, group_id=group.id, user_id=u.id))
        added += 1
    db.flush()
    for u in users:  # courses assigned to the group reach new members straight away
        tracking.sync_rules_for(db, group.tenant_id, u)
    return added


def group_row(db: Session, g: LmsGroup, counts: dict[str, int] | None = None) -> dict[str, Any]:
    n = (counts or {}).get(g.id)
    if n is None:
        n = (
            db.scalar(
                select(func.count())
                .select_from(LmsGroupMember)
                .where(LmsGroupMember.group_id == g.id)
            )
            or 0
        )
    return {"id": g.id, "name": g.name, "description": g.description, "members": n}


def delete_group(db: Session, g: LmsGroup) -> None:
    db.execute(
        delete(LmsAssignment).where(
            LmsAssignment.tenant_id == g.tenant_id,
            LmsAssignment.audience == "group",
            LmsAssignment.value == g.id,
        )
    )
    db.execute(delete(LmsGroupMember).where(LmsGroupMember.group_id == g.id))
    db.delete(g)


# --------------------------------------------------------------------------- paths


def path_in_tenant(db: Session, tenant_id: str, path_id: str) -> LmsPath:
    p = db.get(LmsPath, path_id)
    if p is None or p.tenant_id != tenant_id:
        raise NotFound("Learning path not found")
    return p


def path_course_ids(db: Session, path_id: str) -> list[str]:
    return list(
        db.scalars(
            select(LmsPathCourse.course_id)
            .where(LmsPathCourse.path_id == path_id)
            .order_by(LmsPathCourse.ordinal)
        )
    )


def set_path_courses(db: Session, path: LmsPath, course_ids: list[str]) -> None:
    if len(set(course_ids)) != len(course_ids):
        raise ValidationFailed("A course can be on a path only once")
    found = {
        c.id
        for c in db.scalars(
            select(LmsCourse).where(
                LmsCourse.id.in_(course_ids), LmsCourse.tenant_id == path.tenant_id
            )
        )
    }
    if found != set(course_ids):
        raise ValidationFailed("Some courses are not in this organisation")
    db.execute(delete(LmsPathCourse).where(LmsPathCourse.path_id == path.id))
    db.flush()
    for n, cid in enumerate(course_ids, 1):
        db.add(LmsPathCourse(tenant_id=path.tenant_id, path_id=path.id, course_id=cid, ordinal=n))
    db.flush()
    # Rules made earlier for the whole path follow its courses.
    rules = db.scalars(select(LmsAssignment).where(LmsAssignment.path_id == path.id)).all()
    seen = {(r.audience, r.value, r.due_days) for r in rules}
    existing = {(r.course_id, r.audience, r.value) for r in rules}
    for cid in course_ids:
        for audience, value, due in seen:
            if (cid, audience, value) not in existing:
                db.add(
                    LmsAssignment(
                        tenant_id=path.tenant_id,
                        course_id=cid,
                        audience=audience,
                        value=value,
                        due_days=due,
                        path_id=path.id,
                    )
                )
    for r in rules:
        if r.course_id not in course_ids:
            db.delete(r)
    db.flush()


def assign_path(
    db: Session, path: LmsPath, audience: str, value: str | None, due_days: int | None
) -> int:
    """Rule each course of the path for an audience. Returns how many people were newly enrolled."""
    added = 0
    for cid in path_course_ids(db, path.id):
        course = db.get(LmsCourse, cid)
        if course is None:
            continue
        rule = db.scalar(
            select(LmsAssignment).where(
                LmsAssignment.course_id == cid,
                LmsAssignment.audience == audience,
                LmsAssignment.value == value,
                LmsAssignment.path_id == path.id,
            )
        )
        if rule is None:
            rule = LmsAssignment(
                tenant_id=path.tenant_id,
                course_id=cid,
                audience=audience,
                value=value,
                due_days=due_days,
                path_id=path.id,
            )
            db.add(rule)
            db.flush()
        else:
            rule.due_days = due_days
        if course.status == LmsCourseStatus.PUBLISHED:
            added += tracking.apply_assignment(db, course, rule)
    return added


def path_rules(db: Session, path_id: str) -> list[dict[str, Any]]:
    rows = db.scalars(select(LmsAssignment).where(LmsAssignment.path_id == path_id)).all()
    out: dict[tuple, dict[str, Any]] = {}
    for r in rows:
        out[(r.audience, r.value)] = {
            "audience": r.audience,
            "value": r.value,
            "due_days": r.due_days,
        }
    return list(out.values())


def remove_path_rule(db: Session, path: LmsPath, audience: str, value: str | None) -> None:
    db.execute(
        delete(LmsAssignment).where(
            LmsAssignment.path_id == path.id,
            LmsAssignment.audience == audience,
            LmsAssignment.value == value if value else LmsAssignment.value.is_(None),
        )
    )


# --------------------------------------------------------------------------- prerequisites


def set_prerequisites(db: Session, course: LmsCourse, ids: list[str]) -> None:
    ids = list(dict.fromkeys(ids))
    if course.id in ids:
        raise ValidationFailed("A course cannot be its own prerequisite")
    rows = {
        c.id: c
        for c in db.scalars(
            select(LmsCourse).where(LmsCourse.id.in_(ids), LmsCourse.tenant_id == course.tenant_id)
        )
    }
    if set(rows) != set(ids):
        raise ValidationFailed("Some prerequisite courses are not in this organisation")
    # Refuse a loop: following prerequisites from any of them must never come back here.
    stack, seen = list(ids), set()
    while stack:
        cid = stack.pop()
        if cid == course.id:
            raise ValidationFailed("That would make the courses wait on each other")
        if cid in seen:
            continue
        seen.add(cid)
        c = rows.get(cid) or db.get(LmsCourse, cid)
        stack.extend((c.prerequisite_ids or []) if c else [])
    course.prerequisite_ids = ids


def blockers(db: Session, course: LmsCourse, user_id: str) -> list[dict[str, str]]:
    """Courses this person must finish first: named prerequisites, and the course before this
    one on any ordered learning path."""
    need: list[str] = list(course.prerequisite_ids or [])
    links = db.execute(
        select(LmsPath.id, LmsPath.sequential)
        .join(LmsPathCourse, LmsPathCourse.path_id == LmsPath.id)
        .where(LmsPathCourse.course_id == course.id)
    ).all()
    for path_id, sequential in links:
        if not sequential:
            continue
        order = path_course_ids(db, path_id)
        i = order.index(course.id)
        if i > 0:
            need.append(order[i - 1])
    need = list(dict.fromkeys(need))
    if not need:
        return []
    done = set(
        db.scalars(
            select(LmsEnrolment.course_id).where(
                LmsEnrolment.user_id == user_id,
                LmsEnrolment.course_id.in_(need),
                or_(LmsEnrolment.completed_at.is_not(None), LmsEnrolment.cycle > 1),
            )
        )
    )
    out = []
    for cid in need:
        if cid in done:
            continue
        c = db.get(LmsCourse, cid)
        if c is not None and c.status == LmsCourseStatus.PUBLISHED:
            out.append({"id": c.id, "title": c.title})
    return out


def require_unblocked(db: Session, course: LmsCourse, user_id: str) -> None:
    waiting = blockers(db, course, user_id)
    if waiting:
        raise InvalidState(f"Finish “{waiting[0]['title']}” before this course")
