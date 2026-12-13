"""Learning: course management for client staff, and the learner's own courses."""

from __future__ import annotations

import json
import re
from typing import Annotated, Any, Literal
from urllib.parse import urlencode

from fastapi import APIRouter, File, Form, Request, Response, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from app.api.deps import DB, CurrentPrincipal, requires
from app.api.routes.sources import read_upload
from app.core.errors import Conflict, Forbidden, InvalidState, NotFound, ValidationFailed
from app.core.security import Capability
from app.models import (
    LmsAssignment,
    LmsAttempt,
    LmsCertificate,
    LmsCourse,
    LmsCourseStatus,
    LmsEnrolment,
    LmsGroup,
    LmsItem,
    LmsItemKind,
    LmsPackage,
    Organisation,
    Programme,
    User,
    utcnow,
)
from app.services.lms import groups, packages, reports, runtime, tracking, uploads, views

router = APIRouter(tags=["learning"])
manage = requires(Capability.LMS_MANAGE)
report = requires(Capability.LMS_REPORT)


# =========================================================================== management


class CourseIn(BaseModel):
    title: str = Field(min_length=2, max_length=300)
    summary: str = Field(default="", max_length=2000)
    category: str = Field(default="", max_length=100)
    pass_mark: int = Field(default=80, ge=1, le=100)
    certificate: bool = True
    sequential: bool = False
    self_enrol: bool = False


class CoursePatch(BaseModel):
    title: str | None = Field(default=None, min_length=2, max_length=300)
    summary: str | None = Field(default=None, max_length=2000)
    category: str | None = Field(default=None, max_length=100)
    pass_mark: int | None = Field(default=None, ge=1, le=100)
    certificate: bool | None = None
    sequential: bool | None = None
    self_enrol: bool | None = None
    prerequisite_ids: list[str] | None = Field(default=None, max_length=20)
    valid_months: int | None = Field(default=None, ge=0, le=120)


class ItemIn(BaseModel):
    kind: Literal["lesson", "quiz", "link"]
    title: str = Field(min_length=1, max_length=300)
    minutes: int = Field(default=5, ge=0, le=600)
    required: bool = True
    config: dict[str, Any] = Field(default_factory=dict)
    task_ids: list[str] = Field(default_factory=list, max_length=20)
    object_keys: list[str] = Field(default_factory=list, max_length=20)


class ItemPatch(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=300)
    minutes: int | None = Field(default=None, ge=0, le=600)
    required: bool | None = None
    config: dict[str, Any] | None = None
    task_ids: list[str] | None = None
    object_keys: list[str] | None = None


class OrderIn(BaseModel):
    item_ids: list[str]


class AssignmentIn(BaseModel):
    audience: Literal["all", "role", "group"] = "all"
    value: str | None = Field(default=None, max_length=64)
    due_days: int | None = Field(default=None, ge=1, le=730)


class EnrolIn(BaseModel):
    user_ids: list[str] = Field(min_length=1, max_length=500)
    due_days: int | None = Field(default=None, ge=1, le=730)


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:48] or "course"


def _new_code(db: DB, tenant_id: str, title: str) -> str:
    base = _slug(title)
    code, n = base, 1
    while db.scalar(
        select(LmsCourse.id).where(LmsCourse.tenant_id == tenant_id, LmsCourse.code == code)
    ):
        n += 1
        code = f"{base}-{n}"
    return code


def _course(db: DB, principal: CurrentPrincipal, course_id: str) -> LmsCourse:
    return tracking.course_with_items(db, principal.tenant_id, course_id)


def _editable(course: LmsCourse) -> None:
    if course.status == LmsCourseStatus.ARCHIVED:
        raise InvalidState("Restore this course before editing it")


def _renumber(course: LmsCourse) -> None:
    for n, it in enumerate(course.items, 1):
        it.ordinal = n


@router.get("/lms/courses", dependencies=[manage])
def list_courses(db: DB, principal: CurrentPrincipal) -> list[dict]:
    courses = db.scalars(
        select(LmsCourse)
        .where(LmsCourse.tenant_id == principal.tenant_id)
        .order_by(LmsCourse.created_at.desc())
    ).all()
    rows = db.execute(
        select(LmsEnrolment.course_id, LmsEnrolment.status, func.count())
        .where(LmsEnrolment.tenant_id == principal.tenant_id, ~LmsEnrolment.preview)
        .group_by(LmsEnrolment.course_id, LmsEnrolment.status)
    ).all()
    counts: dict[str, dict[str, int]] = {}
    for cid, status, n in rows:
        c = counts.setdefault(cid, {"enrolled": 0, "completed": 0})
        c["enrolled"] += n
        if status == "completed":
            c["completed"] += n
    return [views.course_row(db, c, counts) for c in courses]


@router.post("/lms/courses", status_code=201, dependencies=[manage])
def create_course(body: CourseIn, db: DB, principal: CurrentPrincipal) -> dict:
    course = LmsCourse(
        tenant_id=principal.tenant_id,
        code=_new_code(db, principal.tenant_id, body.title),
        created_by=principal.user_id,
        **body.model_dump(),
    )
    db.add(course)
    db.flush()
    tracking.log(db, principal, "lms.course_created", "lms_course", course.id, title=course.title)
    db.commit()
    return views.course_detail(db, tracking.course_with_items(db, principal.tenant_id, course.id))


@router.get("/lms/courses/{course_id}", dependencies=[manage])
def get_course(course_id: str, db: DB, principal: CurrentPrincipal) -> dict:
    course = _course(db, principal, course_id)
    out = views.course_detail(db, course)
    names = {
        g.id: g.name
        for g in db.scalars(select(LmsGroup).where(LmsGroup.tenant_id == principal.tenant_id))
    }
    out["assignments"] = [
        {
            "id": a.id,
            "audience": a.audience,
            "value": a.value,
            "label": names.get(a.value or "", a.value) if a.audience == "group" else a.value,
            "due_days": a.due_days,
            "path_id": a.path_id,
        }
        for a in db.scalars(select(LmsAssignment).where(LmsAssignment.course_id == course.id))
    ]
    return out


@router.patch("/lms/courses/{course_id}", dependencies=[manage])
def update_course(course_id: str, body: CoursePatch, db: DB, principal: CurrentPrincipal) -> dict:
    course = _course(db, principal, course_id)
    _editable(course)
    changes = body.model_dump(exclude_unset=True)
    if "prerequisite_ids" in changes:
        groups.set_prerequisites(db, course, changes.pop("prerequisite_ids") or [])
    if "valid_months" in changes:
        course.valid_months = changes.pop("valid_months") or None
    for k, v in changes.items():
        if v is not None:
            setattr(course, k, v)
    tracking.log(db, principal, "lms.course_updated", "lms_course", course.id)
    db.commit()
    return views.course_detail(db, course)


@router.post("/lms/courses/{course_id}/publish", dependencies=[manage])
def publish_course(course_id: str, db: DB, principal: CurrentPrincipal) -> dict:
    course = _course(db, principal, course_id)
    if not course.items:
        raise InvalidState("Add at least one step before publishing")
    if not any(i.required for i in course.items):
        raise InvalidState("At least one step must be required")
    course.status = LmsCourseStatus.PUBLISHED
    course.published_at = course.published_at or utcnow()
    # Standing rules start working the moment a course goes live.
    for rule in db.scalars(select(LmsAssignment).where(LmsAssignment.course_id == course.id)):
        tracking.apply_assignment(db, course, rule)
    tracking.log(db, principal, "lms.course_published", "lms_course", course.id)
    db.commit()
    return views.course_detail(db, course)


@router.post("/lms/courses/{course_id}/unpublish", dependencies=[manage])
def unpublish_course(course_id: str, db: DB, principal: CurrentPrincipal) -> dict:
    course = _course(db, principal, course_id)
    course.status = LmsCourseStatus.DRAFT
    tracking.log(db, principal, "lms.course_unpublished", "lms_course", course.id)
    db.commit()
    return views.course_detail(db, course)


@router.post("/lms/courses/{course_id}/archive", dependencies=[manage])
def archive_course(course_id: str, db: DB, principal: CurrentPrincipal) -> dict:
    course = _course(db, principal, course_id)
    course.status = LmsCourseStatus.ARCHIVED
    tracking.log(db, principal, "lms.course_archived", "lms_course", course.id)
    db.commit()
    return views.course_detail(db, course)


@router.post("/lms/courses/{course_id}/duplicate", status_code=201, dependencies=[manage])
def duplicate_course(course_id: str, db: DB, principal: CurrentPrincipal) -> dict:
    src = _course(db, principal, course_id)
    copy = LmsCourse(
        tenant_id=src.tenant_id,
        code=_new_code(db, src.tenant_id, f"{src.title} copy"),
        title=f"{src.title} (copy)",
        summary=src.summary,
        category=src.category,
        pass_mark=src.pass_mark,
        certificate=src.certificate,
        sequential=src.sequential,
        self_enrol=src.self_enrol,
        programme_code=src.programme_code,
        created_by=principal.user_id,
    )
    db.add(copy)
    db.flush()
    for it in src.items:
        db.add(
            LmsItem(
                course_id=copy.id,
                tenant_id=src.tenant_id,
                ordinal=it.ordinal,
                kind=it.kind,
                title=it.title,
                minutes=it.minutes,
                required=it.required,
                package_id=it.package_id,
                config=it.config,
                task_ids=it.task_ids,
                object_keys=it.object_keys,
            )
        )
    db.commit()
    return views.course_detail(db, tracking.course_with_items(db, src.tenant_id, copy.id))


@router.delete("/lms/courses/{course_id}", status_code=204, dependencies=[manage])
def delete_course(course_id: str, db: DB, principal: CurrentPrincipal) -> Response:
    course = _course(db, principal, course_id)
    if db.scalar(
        select(func.count())
        .select_from(LmsEnrolment)
        .where(LmsEnrolment.course_id == course.id, ~LmsEnrolment.preview)
    ):
        raise Conflict("People have already taken this course. Archive it instead.")
    enrol_ids = list(db.scalars(select(LmsEnrolment.id).where(LmsEnrolment.course_id == course.id)))
    doomed: list[Any] = list(
        db.scalars(select(LmsCertificate).where(LmsCertificate.course_id == course.id))
    )
    if enrol_ids:
        doomed += db.scalars(select(LmsAttempt).where(LmsAttempt.enrolment_id.in_(enrol_ids))).all()
    doomed += db.scalars(select(LmsEnrolment).where(LmsEnrolment.course_id == course.id)).all()
    doomed += db.scalars(select(LmsAssignment).where(LmsAssignment.course_id == course.id)).all()
    for row in doomed:
        db.delete(row)
    db.flush()
    tracking.log(db, principal, "lms.course_deleted", "lms_course", course.id, title=course.title)
    db.delete(course)
    db.commit()
    return Response(status_code=204)


# ---- steps


@router.post("/lms/courses/{course_id}/items", status_code=201, dependencies=[manage])
def add_item(course_id: str, body: ItemIn, db: DB, principal: CurrentPrincipal) -> dict:
    course = _course(db, principal, course_id)
    _editable(course)
    kind = LmsItemKind(body.kind)
    item = LmsItem(
        course_id=course.id,
        tenant_id=course.tenant_id,
        ordinal=len(course.items) + 1,
        kind=kind,
        title=body.title,
        minutes=body.minutes,
        required=body.required,
        config=tracking.validate_config(kind, body.config),
        task_ids=body.task_ids,
        object_keys=body.object_keys,
    )
    db.add(item)
    tracking.log(db, principal, "lms.item_added", "lms_course", course.id, kind=body.kind)
    db.commit()
    db.refresh(course)
    return views.course_detail(db, tracking.course_with_items(db, course.tenant_id, course.id))


def _attach_package(
    db: DB,
    principal: CurrentPrincipal,
    course: LmsCourse,
    data: bytes,
    filename: str,
    title: str,
    minutes: int,
) -> int:
    """Store a package and add it to the course: one step, or one per launchable unit."""
    pkg = packages.store_package(
        db,
        tenant_id=course.tenant_id,
        data=data,
        filename=filename or "package.zip",
        user_id=principal.user_id,
    )
    scos = pkg.manifest.get("scos") or []
    base = len(course.items)
    if len(scos) > 1:
        each = max(1, minutes // len(scos))
        for n, sco in enumerate(scos, 1):
            db.add(
                LmsItem(
                    course_id=course.id,
                    tenant_id=course.tenant_id,
                    ordinal=base + n,
                    kind=LmsItemKind.PACKAGE,
                    title=sco["title"][:300],
                    minutes=each,
                    package_id=pkg.id,
                    config={"launch": sco["launch"], "sco": sco["id"]},
                )
            )
        added = len(scos)
    else:
        db.add(
            LmsItem(
                course_id=course.id,
                tenant_id=course.tenant_id,
                ordinal=base + 1,
                kind=LmsItemKind.PACKAGE,
                title=(title.strip() or pkg.title)[:300],
                minutes=minutes,
                package_id=pkg.id,
                config={},
            )
        )
        added = 1
    tracking.log(
        db, principal, "lms.package_uploaded", "lms_course", course.id, standard=pkg.standard
    )
    return added


def _attach_video(
    db: DB,
    principal: CurrentPrincipal,
    course: LmsCourse,
    data: bytes,
    filename: str,
    title: str,
    minutes: int,
) -> None:
    info = uploads.store_video(course.tenant_id, filename, data)
    db.add(
        LmsItem(
            course_id=course.id,
            tenant_id=course.tenant_id,
            ordinal=len(course.items) + 1,
            kind=LmsItemKind.VIDEO,
            title=(title.strip() or filename.rsplit(".", 1)[0])[:300],
            minutes=minutes,
            config=info,
        )
    )
    tracking.log(db, principal, "lms.video_uploaded", "lms_course", course.id)


@router.post("/lms/courses/{course_id}/packages", status_code=201, dependencies=[manage])
async def add_package(
    course_id: str,
    db: DB,
    principal: CurrentPrincipal,
    file: Annotated[UploadFile, File()],
    title: Annotated[str, Form()] = "",
    minutes: Annotated[int, Form()] = 15,
) -> dict:
    course = _course(db, principal, course_id)
    _editable(course)
    data = await read_upload(file)
    _attach_package(db, principal, course, data, file.filename or "package.zip", title, minutes)
    db.commit()
    return views.course_detail(db, tracking.course_with_items(db, course.tenant_id, course.id))


# ---- big files in pieces


class UploadStart(BaseModel):
    filename: str = Field(min_length=1, max_length=300)
    size: int = Field(gt=0)
    purpose: Literal["package", "video"]


class UploadFinish(BaseModel):
    course_id: str
    title: str = Field(default="", max_length=300)
    minutes: int = Field(default=15, ge=0, le=600)


@router.post("/lms/uploads", status_code=201, dependencies=[manage])
def start_upload(body: UploadStart, db: DB, principal: CurrentPrincipal) -> dict:
    out = uploads.start(
        db,
        tenant_id=principal.tenant_id,
        user_id=principal.user_id,
        filename=body.filename,
        size=body.size,
        purpose=body.purpose,
    )
    db.commit()
    return out


@router.put("/lms/uploads/{upload_id}/chunks/{index}", dependencies=[manage])
async def put_chunk(
    upload_id: str, index: int, request: Request, db: DB, principal: CurrentPrincipal
) -> dict:
    data = await request.body()
    have = uploads.put_chunk(
        db,
        tenant_id=principal.tenant_id,
        user_id=principal.user_id,
        upload_id=upload_id,
        index=index,
        data=data,
    )
    db.commit()
    return {"received": have}


@router.post("/lms/uploads/{upload_id}/finish", status_code=201, dependencies=[manage])
def finish_upload(upload_id: str, body: UploadFinish, db: DB, principal: CurrentPrincipal) -> dict:
    course = _course(db, principal, body.course_id)
    _editable(course)
    row, data = uploads.assemble(
        db, tenant_id=principal.tenant_id, user_id=principal.user_id, upload_id=upload_id
    )
    if row.purpose == "package":
        _attach_package(db, principal, course, data, row.filename, body.title, body.minutes)
    else:
        _attach_video(db, principal, course, data, row.filename, body.title, body.minutes)
    uploads.finish(db, row)
    db.commit()
    return views.course_detail(db, tracking.course_with_items(db, course.tenant_id, course.id))


@router.patch("/lms/items/{item_id}", dependencies=[manage])
def update_item(item_id: str, body: ItemPatch, db: DB, principal: CurrentPrincipal) -> dict:
    item, course = tracking.item_in_tenant(db, principal.tenant_id, item_id)
    _editable(course)
    data = body.model_dump(exclude_unset=True)
    if "config" in data and data["config"] is not None:
        if item.kind == LmsItemKind.PACKAGE:
            data.pop("config")
        else:
            item.config = tracking.validate_config(item.kind, data.pop("config"))
    for k, v in data.items():
        if v is not None:
            setattr(item, k, v)
    db.commit()
    return views.course_detail(db, tracking.course_with_items(db, course.tenant_id, course.id))


@router.delete("/lms/items/{item_id}", dependencies=[manage])
def delete_item(item_id: str, db: DB, principal: CurrentPrincipal) -> dict:
    item, course = tracking.item_in_tenant(db, principal.tenant_id, item_id)
    _editable(course)
    for att in db.scalars(select(LmsAttempt).where(LmsAttempt.item_id == item.id)):
        db.delete(att)
    db.delete(item)
    db.flush()
    course = tracking.course_with_items(db, course.tenant_id, course.id)
    course.items[:] = [i for i in course.items if i.id != item_id]
    _renumber(course)
    for e in db.scalars(select(LmsEnrolment).where(LmsEnrolment.course_id == course.id)):
        tracking.refresh_enrolment(db, e)
    db.commit()
    return views.course_detail(db, tracking.course_with_items(db, course.tenant_id, course.id))


@router.put("/lms/courses/{course_id}/order", dependencies=[manage])
def reorder(course_id: str, body: OrderIn, db: DB, principal: CurrentPrincipal) -> dict:
    course = _course(db, principal, course_id)
    _editable(course)
    by_id = {i.id: i for i in course.items}
    if set(body.item_ids) != set(by_id) or len(body.item_ids) != len(by_id):
        raise ValidationFailed("Send every step of the course exactly once")
    for n, iid in enumerate(body.item_ids, 1):
        by_id[iid].ordinal = n
    db.commit()
    return views.course_detail(db, tracking.course_with_items(db, course.tenant_id, course.id))


# ---- who takes the course


@router.post("/lms/courses/{course_id}/assignments", status_code=201, dependencies=[manage])
def add_assignment(course_id: str, body: AssignmentIn, db: DB, principal: CurrentPrincipal) -> dict:
    course = _course(db, principal, course_id)
    if body.audience == "role" and not body.value:
        raise ValidationFailed("Choose a work role for this rule")
    if body.audience == "group":
        if not body.value:
            raise ValidationFailed("Choose a group for this rule")
        groups.group_in_tenant(db, course.tenant_id, body.value)
    rule = LmsAssignment(
        course_id=course.id,
        tenant_id=course.tenant_id,
        audience=body.audience,
        value=body.value if body.audience in {"role", "group"} else None,
        due_days=body.due_days,
    )
    db.add(rule)
    db.flush()
    added = (
        tracking.apply_assignment(db, course, rule)
        if course.status == LmsCourseStatus.PUBLISHED
        else 0
    )
    tracking.log(
        db, principal, "lms.assignment_added", "lms_course", course.id, audience=body.audience
    )
    db.commit()
    return {"id": rule.id, "enrolled": added}


@router.delete("/lms/assignments/{rule_id}", status_code=204, dependencies=[manage])
def remove_assignment(rule_id: str, db: DB, principal: CurrentPrincipal) -> Response:
    rule = db.get(LmsAssignment, rule_id)
    if rule is None or rule.tenant_id != principal.tenant_id:
        raise NotFound("Rule not found")
    db.delete(rule)
    db.commit()
    return Response(status_code=204)


@router.post("/lms/courses/{course_id}/enrol", dependencies=[manage])
def enrol_people(course_id: str, body: EnrolIn, db: DB, principal: CurrentPrincipal) -> dict:
    course = _course(db, principal, course_id)
    if course.status != LmsCourseStatus.PUBLISHED:
        raise InvalidState("Publish the course before enrolling people")
    users = db.scalars(
        select(User).where(
            User.id.in_(body.user_ids), User.tenant_id == course.tenant_id, User.active
        )
    ).all()
    if len(users) != len(set(body.user_ids)):
        raise ValidationFailed("Some people are not in this organisation")
    for u in users:
        tracking.enrol(db, course, u.id, source="manual", due_days=body.due_days)
    tracking.log(db, principal, "lms.enrolled", "lms_course", course.id, people=len(users))
    db.commit()
    return {"enrolled": len(users)}


@router.delete("/lms/enrolments/{enrolment_id}", status_code=204, dependencies=[manage])
def unenrol(enrolment_id: str, db: DB, principal: CurrentPrincipal) -> Response:
    e = db.get(LmsEnrolment, enrolment_id)
    if e is None or e.tenant_id != principal.tenant_id:
        raise NotFound("Enrolment not found")
    for att in db.scalars(select(LmsAttempt).where(LmsAttempt.enrolment_id == e.id)):
        db.delete(att)
    db.delete(e)
    db.commit()
    return Response(status_code=204)


@router.post("/lms/enrolments/{enrolment_id}/reset", dependencies=[manage])
def reset_enrolment(enrolment_id: str, db: DB, principal: CurrentPrincipal) -> dict:
    e = db.get(LmsEnrolment, enrolment_id)
    if e is None or e.tenant_id != principal.tenant_id:
        raise NotFound("Enrolment not found")
    for att in db.scalars(select(LmsAttempt).where(LmsAttempt.enrolment_id == e.id)):
        db.delete(att)
    e.status, e.progress, e.score = "not_started", 0, None
    e.started_at = e.completed_at = e.last_activity_at = None
    tracking.log(db, principal, "lms.enrolment_reset", "lms_course", e.course_id)
    db.commit()
    return {"status": e.status}


@router.post("/lms/from-programme/{programme_code}", status_code=201, dependencies=[manage])
def from_programme(programme_code: str, db: DB, principal: CurrentPrincipal) -> dict:
    """Start a course from a programme: one lesson per module, each already linked to the
    approved guides the module teaches."""
    prog = db.scalar(
        select(Programme).where(
            Programme.tenant_id == principal.tenant_id, Programme.code == programme_code
        )
    )
    if prog is None:
        raise NotFound("Programme not found")
    course = LmsCourse(
        tenant_id=prog.tenant_id,
        code=_new_code(db, prog.tenant_id, prog.title),
        title=prog.title,
        summary=prog.summary,
        programme_code=prog.code,
        created_by=principal.user_id,
    )
    db.add(course)
    db.flush()
    for n, m in enumerate(prog.modules, 1):
        title = m.titles.get("en") or next(iter(m.titles.values()), m.code)
        db.add(
            LmsItem(
                course_id=course.id,
                tenant_id=prog.tenant_id,
                ordinal=n,
                kind=LmsItemKind.LESSON,
                title=title,
                minutes=m.minutes,
                config={
                    "blocks": [
                        {"type": "heading", "text": title},
                        {
                            "type": "text",
                            "text": "Write the lesson here, or swap this step for a SCORM package.",
                        },
                    ]
                },
                task_ids=m.task_ids,
                object_keys=m.object_keys,
            )
        )
    tracking.log(
        db, principal, "lms.course_from_programme", "lms_course", course.id, programme=prog.code
    )
    db.commit()
    return views.course_detail(db, tracking.course_with_items(db, course.tenant_id, course.id))


# ---- reports


@router.get("/lms/reports/overview", dependencies=[report])
def overview(db: DB, principal: CurrentPrincipal) -> dict:
    return reports.overview(db, principal.tenant_id)


@router.get("/lms/reports/courses/{course_id}", dependencies=[report])
def course_report(course_id: str, db: DB, principal: CurrentPrincipal) -> dict:
    return reports.course_report(db, _course(db, principal, course_id))


@router.get("/lms/reports/courses/{course_id}/export.csv", dependencies=[report])
def course_csv(course_id: str, db: DB, principal: CurrentPrincipal) -> Response:
    course = _course(db, principal, course_id)
    body = reports.learner_csv(reports.course_report(db, course))
    return Response(
        body,
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{course.code}-results.csv"'},
    )


@router.get("/lms/people", dependencies=[manage])
def people(db: DB, principal: CurrentPrincipal) -> list[dict]:
    rows = db.scalars(
        select(User)
        .where(User.tenant_id == principal.tenant_id, User.active)
        .order_by(User.display_name)
    ).all()
    return [
        {"id": u.id, "name": u.display_name, "work_role": u.work_role}
        for u in rows
        if "worker" in (u.roles or [])
    ]


# =========================================================================== learner


def _published(db: DB, principal: CurrentPrincipal, course_id: str) -> LmsCourse:
    course = tracking.course_with_items(db, principal.tenant_id, course_id)
    if course.status != LmsCourseStatus.PUBLISHED and not principal.can(Capability.LMS_MANAGE):
        raise NotFound("Course not found")
    return course


def _my_enrolment(db: DB, principal: CurrentPrincipal, course: LmsCourse) -> LmsEnrolment:
    e = db.scalar(
        select(LmsEnrolment).where(
            LmsEnrolment.course_id == course.id, LmsEnrolment.user_id == principal.user_id
        )
    )
    if e is None:
        raise Forbidden("You are not enrolled in this course")
    return e


@router.get("/learn/courses")
def my_courses(db: DB, principal: CurrentPrincipal) -> dict:
    user = db.get(User, principal.user_id)
    if user is not None:
        tracking.sync_rules_for(db, principal.tenant_id, user)
        db.commit()
    courses = {
        c.id: c
        for c in db.scalars(
            select(LmsCourse)
            .options()
            .where(
                LmsCourse.tenant_id == principal.tenant_id,
                LmsCourse.status == LmsCourseStatus.PUBLISHED,
            )
        )
    }
    mine = {
        e.course_id: e
        for e in db.scalars(
            select(LmsEnrolment).where(
                LmsEnrolment.tenant_id == principal.tenant_id,
                LmsEnrolment.user_id == principal.user_id,
            )
        )
    }
    assigned, catalogue = [], []
    for c in courses.values():
        e = mine.get(c.id)
        if e is not None:
            assigned.append(views.my_course_row(db, c, e))
        elif c.self_enrol:
            catalogue.append(views.my_course_row(db, c, None))
    order = {"overdue": 0, "in_progress": 1, "not_started": 2, "completed": 3}
    assigned.sort(
        key=lambda r: (order["overdue"] if r["overdue"] else order.get(r["status"], 4), r["title"])
    )
    done = [r for r in assigned if r["status"] == "completed"]
    return {
        "assigned": [r for r in assigned if r["status"] != "completed"],
        "completed": done,
        "catalogue": catalogue,
    }


@router.post("/learn/courses/{course_id}/enrol", status_code=201)
def self_enrol(course_id: str, db: DB, principal: CurrentPrincipal) -> dict:
    course = _published(db, principal, course_id)
    if not course.self_enrol:
        raise Forbidden("This course is assigned by your manager")
    tracking.enrol(db, course, principal.user_id, source="self")
    db.commit()
    return {"enrolled": True}


@router.get("/learn/courses/{course_id}")
def my_course(course_id: str, db: DB, principal: CurrentPrincipal) -> dict:
    course = _published(db, principal, course_id)
    e = db.scalar(
        select(LmsEnrolment).where(
            LmsEnrolment.course_id == course.id, LmsEnrolment.user_id == principal.user_id
        )
    )
    if e is None:
        if course.self_enrol or principal.can(Capability.LMS_MANAGE):
            # Staff preview the course as a learner; their results never reach the reports.
            e = tracking.enrol(
                db, course, principal.user_id, source="self", preview=not course.self_enrol
            )
            db.commit()
        else:
            raise Forbidden("You are not enrolled in this course")
    return views.my_course(db, principal, course, e)


@router.get("/learn/items/{item_id}")
def my_item(item_id: str, db: DB, principal: CurrentPrincipal) -> dict:
    item, course = tracking.item_in_tenant(db, principal.tenant_id, item_id)
    course = tracking.course_with_items(db, principal.tenant_id, course.id)
    e = _my_enrolment(db, principal, course)
    _guard_order(db, course, item, e)
    att = db.scalar(
        select(LmsAttempt).where(LmsAttempt.enrolment_id == e.id, LmsAttempt.item_id == item.id)
    )
    return views.my_item(db, principal, course, item, att)


def _guard_order(db: DB, course: LmsCourse, item: LmsItem, e: LmsEnrolment) -> None:
    if not e.preview:
        groups.require_unblocked(db, course, e.user_id)
    if not course.sequential:
        return
    attempts = {
        a.item_id: a for a in db.scalars(select(LmsAttempt).where(LmsAttempt.enrolment_id == e.id))
    }
    for it in course.items:
        if it.id == item.id:
            return
        if it.required and not (attempts.get(it.id) and attempts[it.id].status in tracking.DONE):
            raise InvalidState(f"Finish “{it.title}” first")


@router.post("/learn/items/{item_id}/launch")
def launch(item_id: str, request: Request, db: DB, principal: CurrentPrincipal) -> dict:
    """Open a SCORM, xAPI or cmi5 step. Returns the address of the content for the player."""
    item, course = tracking.item_in_tenant(db, principal.tenant_id, item_id)
    course = tracking.course_with_items(db, principal.tenant_id, course.id)
    if item.kind == LmsItemKind.VIDEO:
        e = _my_enrolment(db, principal, course)
        _guard_order(db, course, item, e)
        att = tracking.get_attempt(db, e, item)
        tracking.touch(db, e)
        db.commit()
        token = runtime.issue_launch_token(att.id, principal.user_id, principal.tenant_id)
        return {
            "url": f"/api/lms/media/{token}",
            "standard": "video",
            "attempt_id": att.id,
            "mime": item.config.get("mime", "video/mp4"),
        }
    if item.kind != LmsItemKind.PACKAGE or not item.package_id:
        raise InvalidState("This step is not a package")
    e = _my_enrolment(db, principal, course)
    _guard_order(db, course, item, e)
    pkg = db.get(LmsPackage, item.package_id)
    if pkg is None:
        raise NotFound("Package missing")
    att = tracking.get_attempt(db, e, item)
    tracking.touch(db, e)
    db.commit()
    token = runtime.issue_launch_token(att.id, principal.user_id, principal.tenant_id)
    url = f"/api/lms/play/{token}/{item.config.get('launch') or pkg.launch_path}"
    if pkg.standard in {"xapi", "cmi5"}:
        # xAPI and cmi5 content learns where to report from the address it is opened with.
        origin = request.headers.get("origin") or str(request.base_url).rstrip("/")
        actor = {
            "objectType": "Agent",
            "name": principal.display_name,
            "account": {"homePage": origin, "name": principal.user_id},
        }
        params = {
            "endpoint": f"{origin}/api/lms/xapi/{token}/",
            "actor": json.dumps(actor),
            "registration": att.id,
            "activity_id": pkg.manifest.get("activity_id", ""),
            "activityId": pkg.manifest.get("activity_id", ""),
        }
        if pkg.standard == "cmi5":
            params["fetch"] = f"{origin}/api/lms/cmi5/{token}/fetch"
        sep = "&" if "?" in url else "?"
        url = f"{url}{sep}{urlencode(params)}"
    return {"url": url, "standard": pkg.standard, "attempt_id": att.id}


@router.post("/learn/items/{item_id}/complete")
def complete(item_id: str, db: DB, principal: CurrentPrincipal) -> dict:
    """Mark a lesson or link as done."""
    item, course = tracking.item_in_tenant(db, principal.tenant_id, item_id)
    course = tracking.course_with_items(db, principal.tenant_id, course.id)
    if item.kind not in {LmsItemKind.LESSON, LmsItemKind.LINK, LmsItemKind.VIDEO}:
        raise InvalidState("This step is completed by its own content")
    e = _my_enrolment(db, principal, course)
    _guard_order(db, course, item, e)
    att = tracking.get_attempt(db, e, item)
    tracking.apply_outcome(db, att, status="completed", score=None)
    db.commit()
    return views.my_course(db, principal, course, e)


class QuizIn(BaseModel):
    answers: dict[str, list[str]]


@router.post("/learn/items/{item_id}/submit")
def submit_quiz(item_id: str, body: QuizIn, db: DB, principal: CurrentPrincipal) -> dict:
    item, course = tracking.item_in_tenant(db, principal.tenant_id, item_id)
    course = tracking.course_with_items(db, principal.tenant_id, course.id)
    if item.kind != LmsItemKind.QUIZ:
        raise InvalidState("This step is not a quiz")
    e = _my_enrolment(db, principal, course)
    _guard_order(db, course, item, e)
    att = tracking.get_attempt(db, e, item)
    result = tracking.grade_quiz(db, course, item, att, body.answers)
    db.commit()
    result["course"] = views.my_course(db, principal, course, e)
    return result


@router.get("/learn/by-task/{task_id}")
def learning_for_task(task_id: str, db: DB, principal: CurrentPrincipal) -> list[dict]:
    """Steps in the learner's own courses that teach this task: "learn" beside "do"."""
    rows = db.execute(
        select(LmsItem, LmsCourse, LmsEnrolment)
        .join(LmsCourse, LmsCourse.id == LmsItem.course_id)
        .join(LmsEnrolment, LmsEnrolment.course_id == LmsCourse.id)
        .where(
            LmsItem.tenant_id == principal.tenant_id,
            LmsCourse.status == LmsCourseStatus.PUBLISHED,
            LmsEnrolment.user_id == principal.user_id,
        )
        .order_by(LmsCourse.title, LmsItem.ordinal)
    ).all()
    done = {
        a.item_id
        for a in db.scalars(
            select(LmsAttempt).where(
                LmsAttempt.user_id == principal.user_id, LmsAttempt.status.in_(tracking.DONE)
            )
        )
    }
    return [
        {
            "course_id": c.id,
            "course_title": c.title,
            "item_id": i.id,
            "item_title": i.title,
            "done": i.id in done,
        }
        for i, c, _ in rows
        if task_id in (i.task_ids or [])
    ]


# ---- certificates


def _cert_view(c: LmsCertificate, db: DB | None = None) -> dict:
    org = db.get(Organisation, c.tenant_id) if db is not None else None
    return {
        "brand": {"colour": org.colour, "logo": org.logo} if org else None,
        "id": c.id,
        "number": c.number,
        "verify_code": c.verify_code,
        "holder_name": c.holder_name,
        "course_title": c.course_title,
        "org_name": c.org_name,
        "score": c.score,
        "issued_at": c.issued_at,
        "expires_at": c.expires_at,
        "state": tracking.cert_state(c.expires_at),
    }


@router.get("/learn/certificates")
def my_certificates(db: DB, principal: CurrentPrincipal) -> list[dict]:
    rows = db.scalars(
        select(LmsCertificate)
        .where(
            LmsCertificate.tenant_id == principal.tenant_id,
            LmsCertificate.user_id == principal.user_id,
        )
        .order_by(LmsCertificate.issued_at.desc())
    ).all()
    return [_cert_view(c, db) for c in rows]


@router.get("/learn/certificates/{certificate_id}")
def my_certificate(certificate_id: str, db: DB, principal: CurrentPrincipal) -> dict:
    c = db.get(LmsCertificate, certificate_id)
    if c is None or c.tenant_id != principal.tenant_id:
        raise NotFound("Certificate not found")
    if c.user_id != principal.user_id and not principal.can(Capability.LMS_REPORT):
        raise Forbidden("This certificate belongs to someone else")
    return _cert_view(c, db)


@router.get("/lms/verify/{code}")
def verify_certificate(code: str, db: DB) -> dict:
    """Public: anyone holding a certificate's code can check it is genuine."""
    c = db.scalar(select(LmsCertificate).where(LmsCertificate.verify_code == code))
    if c is None:
        raise NotFound("No certificate matches this code")
    view = _cert_view(c, db)
    return {**view, "valid": view["state"] != "expired", "verify_code": c.verify_code}
