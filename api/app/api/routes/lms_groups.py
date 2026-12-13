"""Groups and learning paths."""

from __future__ import annotations

import re
from typing import Literal

from fastapi import APIRouter, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from app.api.deps import DB, CurrentPrincipal, requires
from app.core.errors import Conflict, ValidationFailed
from app.core.security import Capability
from app.models import (
    LmsCourse,
    LmsCourseStatus,
    LmsEnrolment,
    LmsGroup,
    LmsGroupMember,
    LmsPath,
    User,
)
from app.services.lms import groups, tracking, views

router = APIRouter(tags=["learning"])
manage = requires(Capability.LMS_MANAGE)


# =========================================================================== groups


class GroupIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=300)
    user_ids: list[str] = Field(default_factory=list, max_length=1000)


class GroupPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=300)


class MembersIn(BaseModel):
    user_ids: list[str] = Field(min_length=1, max_length=1000)


def _name_free(db: DB, tenant_id: str, name: str, ignore: str | None = None) -> None:
    other = db.scalar(
        select(LmsGroup.id).where(LmsGroup.tenant_id == tenant_id, LmsGroup.name == name)
    )
    if other and other != ignore:
        raise Conflict(f"There is already a group called “{name}”")


@router.get("/lms/groups", dependencies=[manage])
def list_groups(db: DB, principal: CurrentPrincipal) -> list[dict]:
    rows = db.scalars(
        select(LmsGroup).where(LmsGroup.tenant_id == principal.tenant_id).order_by(LmsGroup.name)
    ).all()
    counts = dict(
        db.execute(
            select(LmsGroupMember.group_id, func.count())
            .where(LmsGroupMember.tenant_id == principal.tenant_id)
            .group_by(LmsGroupMember.group_id)
        ).all()
    )
    return [groups.group_row(db, g, counts | {g.id: counts.get(g.id, 0)}) for g in rows]


@router.post("/lms/groups", status_code=201, dependencies=[manage])
def create_group(body: GroupIn, db: DB, principal: CurrentPrincipal) -> dict:
    name = body.name.strip()
    _name_free(db, principal.tenant_id, name)
    g = LmsGroup(tenant_id=principal.tenant_id, name=name, description=body.description)
    db.add(g)
    db.flush()
    if body.user_ids:
        groups.add_members(db, g, body.user_ids)
    tracking.log(db, principal, "lms.group_created", "lms_group", g.id, name=name)
    db.commit()
    return groups.group_row(db, g)


@router.get("/lms/groups/{group_id}", dependencies=[manage])
def get_group(group_id: str, db: DB, principal: CurrentPrincipal) -> dict:
    g = groups.group_in_tenant(db, principal.tenant_id, group_id)
    ids = groups.member_ids(db, g.id)
    users = db.scalars(select(User).where(User.id.in_(ids)).order_by(User.display_name)).all()
    return {
        **groups.group_row(db, g),
        "people": [
            {"id": u.id, "name": u.display_name, "work_role": u.work_role, "email": u.email}
            for u in users
        ],
    }


@router.patch("/lms/groups/{group_id}", dependencies=[manage])
def update_group(group_id: str, body: GroupPatch, db: DB, principal: CurrentPrincipal) -> dict:
    g = groups.group_in_tenant(db, principal.tenant_id, group_id)
    if body.name is not None:
        _name_free(db, g.tenant_id, body.name.strip(), ignore=g.id)
        g.name = body.name.strip()
    if body.description is not None:
        g.description = body.description
    db.commit()
    return groups.group_row(db, g)


@router.delete("/lms/groups/{group_id}", status_code=204, dependencies=[manage])
def delete_group(group_id: str, db: DB, principal: CurrentPrincipal) -> Response:
    g = groups.group_in_tenant(db, principal.tenant_id, group_id)
    groups.delete_group(db, g)
    tracking.log(db, principal, "lms.group_deleted", "lms_group", g.id)
    db.commit()
    return Response(status_code=204)


@router.post("/lms/groups/{group_id}/members", dependencies=[manage])
def add_members(group_id: str, body: MembersIn, db: DB, principal: CurrentPrincipal) -> dict:
    g = groups.group_in_tenant(db, principal.tenant_id, group_id)
    added = groups.add_members(db, g, body.user_ids)
    db.commit()
    return {"added": added, **groups.group_row(db, g)}


@router.delete("/lms/groups/{group_id}/members/{user_id}", status_code=204, dependencies=[manage])
def remove_member(group_id: str, user_id: str, db: DB, principal: CurrentPrincipal) -> Response:
    g = groups.group_in_tenant(db, principal.tenant_id, group_id)
    row = db.scalar(
        select(LmsGroupMember).where(
            LmsGroupMember.group_id == g.id, LmsGroupMember.user_id == user_id
        )
    )
    if row is not None:
        db.delete(row)
        db.commit()
    return Response(status_code=204)


# =========================================================================== paths


class PathIn(BaseModel):
    title: str = Field(min_length=2, max_length=300)
    summary: str = Field(default="", max_length=2000)
    sequential: bool = True
    course_ids: list[str] = Field(default_factory=list, max_length=40)


class PathPatch(BaseModel):
    title: str | None = Field(default=None, min_length=2, max_length=300)
    summary: str | None = Field(default=None, max_length=2000)
    sequential: bool | None = None
    course_ids: list[str] | None = Field(default=None, max_length=40)


class PathRuleIn(BaseModel):
    audience: Literal["all", "role", "group"] = "all"
    value: str | None = Field(default=None, max_length=64)
    due_days: int | None = Field(default=None, ge=1, le=730)


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:48] or "path"


def _path_code(db: DB, tenant_id: str, title: str) -> str:
    base = _slug(title)
    code, n = base, 1
    while db.scalar(select(LmsPath.id).where(LmsPath.tenant_id == tenant_id, LmsPath.code == code)):
        n += 1
        code = f"{base}-{n}"
    return code


def _path_view(db: DB, p: LmsPath) -> dict:
    ids = groups.path_course_ids(db, p.id)
    courses = {c.id: c for c in db.scalars(select(LmsCourse).where(LmsCourse.id.in_(ids)))}
    names = {
        g.id: g.name for g in db.scalars(select(LmsGroup).where(LmsGroup.tenant_id == p.tenant_id))
    }
    rules = groups.path_rules(db, p.id)
    for r in rules:
        r["label"] = (
            names.get(r["value"] or "", r["value"]) if r["audience"] == "group" else r["value"]
        )
    return {
        "id": p.id,
        "code": p.code,
        "title": p.title,
        "summary": p.summary,
        "sequential": p.sequential,
        "courses": [
            {
                "id": c.id,
                "title": c.title,
                "status": c.status.value,
                "minutes": sum(i.minutes for i in c.items),
            }
            for cid in ids
            if (c := courses.get(cid))
        ],
        "rules": rules,
    }


@router.get("/lms/paths", dependencies=[manage])
def list_paths(db: DB, principal: CurrentPrincipal) -> list[dict]:
    rows = db.scalars(
        select(LmsPath).where(LmsPath.tenant_id == principal.tenant_id).order_by(LmsPath.title)
    ).all()
    return [_path_view(db, p) for p in rows]


@router.post("/lms/paths", status_code=201, dependencies=[manage])
def create_path(body: PathIn, db: DB, principal: CurrentPrincipal) -> dict:
    p = LmsPath(
        tenant_id=principal.tenant_id,
        code=_path_code(db, principal.tenant_id, body.title),
        title=body.title.strip(),
        summary=body.summary,
        sequential=body.sequential,
    )
    db.add(p)
    db.flush()
    groups.set_path_courses(db, p, body.course_ids)
    tracking.log(db, principal, "lms.path_created", "lms_path", p.id, title=p.title)
    db.commit()
    return _path_view(db, p)


@router.patch("/lms/paths/{path_id}", dependencies=[manage])
def update_path(path_id: str, body: PathPatch, db: DB, principal: CurrentPrincipal) -> dict:
    p = groups.path_in_tenant(db, principal.tenant_id, path_id)
    if body.title is not None:
        p.title = body.title.strip()
    if body.summary is not None:
        p.summary = body.summary
    if body.sequential is not None:
        p.sequential = body.sequential
    if body.course_ids is not None:
        groups.set_path_courses(db, p, body.course_ids)
    db.commit()
    return _path_view(db, p)


@router.delete("/lms/paths/{path_id}", status_code=204, dependencies=[manage])
def delete_path(path_id: str, db: DB, principal: CurrentPrincipal) -> Response:
    p = groups.path_in_tenant(db, principal.tenant_id, path_id)
    groups.set_path_courses(db, p, [])
    db.delete(p)
    tracking.log(db, principal, "lms.path_deleted", "lms_path", path_id)
    db.commit()
    return Response(status_code=204)


@router.post("/lms/paths/{path_id}/assignments", status_code=201, dependencies=[manage])
def assign_path(path_id: str, body: PathRuleIn, db: DB, principal: CurrentPrincipal) -> dict:
    p = groups.path_in_tenant(db, principal.tenant_id, path_id)
    if body.audience == "role" and not body.value:
        raise ValidationFailed("Choose a work role for this rule")
    if body.audience == "group":
        if not body.value:
            raise ValidationFailed("Choose a group for this rule")
        groups.group_in_tenant(db, p.tenant_id, body.value)
    if not groups.path_course_ids(db, p.id):
        raise ValidationFailed("Add courses to the path first")
    value = body.value if body.audience in {"role", "group"} else None
    added = groups.assign_path(db, p, body.audience, value, body.due_days)
    tracking.log(db, principal, "lms.path_assigned", "lms_path", p.id, audience=body.audience)
    db.commit()
    return {"enrolled": added, **_path_view(db, p)}


@router.delete("/lms/paths/{path_id}/assignments", dependencies=[manage])
def unassign_path(
    path_id: str, audience: str, db: DB, principal: CurrentPrincipal, value: str | None = None
) -> dict:
    p = groups.path_in_tenant(db, principal.tenant_id, path_id)
    groups.remove_path_rule(db, p, audience, value)
    db.commit()
    return _path_view(db, p)


# =========================================================================== learner


@router.get("/learn/paths")
def my_paths(db: DB, principal: CurrentPrincipal) -> list[dict]:
    """Learning paths that include at least one of my courses, with my place on each."""
    mine = {
        e.course_id: e
        for e in db.scalars(
            select(LmsEnrolment).where(
                LmsEnrolment.tenant_id == principal.tenant_id,
                LmsEnrolment.user_id == principal.user_id,
                ~LmsEnrolment.preview,
            )
        )
    }
    if not mine:
        return []
    out = []
    for p in db.scalars(select(LmsPath).where(LmsPath.tenant_id == principal.tenant_id)):
        ids = groups.path_course_ids(db, p.id)
        if not any(cid in mine for cid in ids):
            continue
        rows = []
        for cid in ids:
            c = db.get(LmsCourse, cid)
            if c is None or c.status != LmsCourseStatus.PUBLISHED:
                continue
            rows.append(views.my_course_row(db, c, mine.get(cid)))
        if not rows:
            continue
        done = sum(1 for r in rows if r["status"] == "completed")
        out.append(
            {
                "id": p.id,
                "title": p.title,
                "summary": p.summary,
                "sequential": p.sequential,
                "done": done,
                "total": len(rows),
                "courses": rows,
            }
        )
    return out
