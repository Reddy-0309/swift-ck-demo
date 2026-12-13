"""How courses look to managers and to learners."""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import Principal
from app.models import (
    ContextCode,
    ContextKind,
    LmsAttempt,
    LmsCertificate,
    LmsCourse,
    LmsEnrolment,
    LmsItem,
    LmsItemKind,
    LmsPackage,
    utcnow,
)
from app.services import delivery
from app.services.lms import groups, tracking


def ordered(c: LmsCourse) -> list[LmsItem]:
    """Steps in course order, even right after a reorder in the same session."""
    return sorted(c.items, key=lambda i: i.ordinal)


def item_view(item: LmsItem, pkg: LmsPackage | None = None, *, manager: bool = False) -> dict:
    out = {
        "id": item.id,
        "ordinal": item.ordinal,
        "kind": item.kind.value,
        "title": item.title,
        "minutes": item.minutes,
        "required": item.required,
        "task_ids": item.task_ids,
        "object_keys": item.object_keys,
        "package": (
            {
                "id": pkg.id,
                "standard": pkg.standard,
                "title": pkg.title,
                "files": pkg.file_count,
                "size_bytes": pkg.size_bytes,
            }
            if pkg
            else None
        ),
    }
    if manager:
        out["config"] = item.config
    return out


def course_row(db: Session, c: LmsCourse, counts: dict[str, dict[str, int]]) -> dict[str, Any]:
    n = counts.get(c.id, {})
    return {
        "id": c.id,
        "code": c.code,
        "title": c.title,
        "summary": c.summary,
        "category": c.category,
        "status": c.status.value,
        "steps": len(c.items),
        "minutes": sum(i.minutes for i in c.items),
        "kinds": sorted({i.kind.value for i in c.items}),
        "enrolled": n.get("enrolled", 0),
        "completed": n.get("completed", 0),
        "certificate": c.certificate,
        "self_enrol": c.self_enrol,
        "programme_code": c.programme_code,
        "published_at": c.published_at,
        "created_at": c.created_at,
    }


def course_detail(db: Session, c: LmsCourse) -> dict[str, Any]:
    pkgs = {
        p.id: p
        for p in db.scalars(
            select(LmsPackage).where(
                LmsPackage.id.in_([i.package_id for i in c.items if i.package_id])
            )
        )
    }
    return {
        "id": c.id,
        "code": c.code,
        "title": c.title,
        "summary": c.summary,
        "category": c.category,
        "status": c.status.value,
        "pass_mark": c.pass_mark,
        "certificate": c.certificate,
        "sequential": c.sequential,
        "self_enrol": c.self_enrol,
        "prerequisite_ids": c.prerequisite_ids or [],
        "valid_months": c.valid_months,
        "programme_code": c.programme_code,
        "published_at": c.published_at,
        "items": [item_view(i, pkgs.get(i.package_id or ""), manager=True) for i in ordered(c)],
    }


# --------------------------------------------------------------------------- learner side


def _guides(db: Session, principal: Principal, tasks: list[str]) -> list[dict]:
    if not tasks:
        return []
    labels = {
        c.code: c.label
        for c in db.scalars(
            select(ContextCode).where(
                ContextCode.tenant_id == principal.tenant_id, ContextCode.kind == ContextKind.TASK
            )
        )
    }
    open_tasks: set[str] = set()
    for v in delivery.eligible_versions(db, principal.tenant_id):
        if principal.work_role in v.applicability.get("roles", []):
            open_tasks.update(v.applicability.get("task_ids", []))
    return [{"task_id": t, "label": labels.get(t, t), "available": t in open_tasks} for t in tasks]


def _state(att: LmsAttempt | None) -> str:
    if att is None:
        return "not_started"
    return "done" if att.status in tracking.DONE else "in_progress"


def my_course_row(db: Session, c: LmsCourse, e: LmsEnrolment | None) -> dict[str, Any]:
    now = utcnow()
    nxt = None
    cert = None
    waiting: list[dict[str, str]] = []
    if e is not None:
        waiting = [] if e.preview else groups.blockers(db, c, e.user_id)
        attempts = {
            a.item_id: a
            for a in db.scalars(select(LmsAttempt).where(LmsAttempt.enrolment_id == e.id))
        }
        nxt = next(
            (i.id for i in ordered(c) if i.required and _state(attempts.get(i.id)) != "done"), None
        )
        cert = db.scalar(
            select(LmsCertificate)
            .where(LmsCertificate.enrolment_id == e.id)
            .order_by(LmsCertificate.issued_at.desc())
            .limit(1)
        )
    expires = cert.expires_at if cert else None
    return {
        "id": c.id,
        "title": c.title,
        "summary": c.summary,
        "category": c.category,
        "steps": len(c.items),
        "minutes": sum(i.minutes for i in c.items),
        "enrolled": e is not None,
        "status": e.status if e else None,
        "progress": e.progress if e else 0,
        "score": e.score if e else None,
        "due_at": e.due_at if e else None,
        "overdue": bool(e and e.due_at and e.status != "completed" and e.due_at < now),
        "completed_at": e.completed_at if e else None,
        "next_item_id": nxt,
        "certificate_id": cert.id if cert else None,
        "certificate_expires_at": expires,
        "certificate_state": tracking.cert_state(expires, now),
        "blocked_by": waiting,
    }


def my_course(db: Session, principal: Principal, c: LmsCourse, e: LmsEnrolment) -> dict[str, Any]:
    attempts = {
        a.item_id: a for a in db.scalars(select(LmsAttempt).where(LmsAttempt.enrolment_id == e.id))
    }
    pkgs = {
        p.id: p
        for p in db.scalars(
            select(LmsPackage).where(
                LmsPackage.id.in_([i.package_id for i in c.items if i.package_id])
            )
        )
    }
    items = []
    locked = False
    waiting = [] if e.preview else groups.blockers(db, c, e.user_id)
    for it in ordered(c):
        att = attempts.get(it.id)
        state = _state(att)
        row = item_view(it, pkgs.get(it.package_id or ""))
        row.update(
            {
                "state": state,
                "score": att.score if att else None,
                "locked": locked or bool(waiting),
                "guides": _guides(db, principal, it.task_ids),
            }
        )
        items.append(row)
        if c.sequential and it.required and state != "done":
            locked = True
    base = my_course_row(db, c, e)
    base.update({"items": items, "pass_mark": c.pass_mark, "sequential": c.sequential})
    return base


def my_item(
    db: Session, principal: Principal, c: LmsCourse, it: LmsItem, att: LmsAttempt | None
) -> dict[str, Any]:
    body: dict[str, Any] = {}
    if it.kind == LmsItemKind.LESSON:
        body = {"blocks": it.config.get("blocks", [])}
    elif it.kind == LmsItemKind.LINK:
        body = {"url": it.config.get("url", ""), "note": it.config.get("note", "")}
    elif it.kind == LmsItemKind.VIDEO:
        body = {
            "mime": it.config.get("mime", "video/mp4"),
            "size_bytes": it.config.get("size_bytes"),
        }
    elif it.kind == LmsItemKind.QUIZ:
        body = {
            "questions": tracking.public_questions(it.config),
            "pass_mark": int(it.config.get("pass_mark") or c.pass_mark),
            "max_tries": it.config.get("max_tries"),
            "last": (
                {
                    "score": att.data.get("last_score"),
                    "results": att.data.get("results", []),
                    "passed": att.status == "passed",
                }
                if att and att.data.get("results")
                else None
            ),
            "tries": att.tries if att else 0,
        }
    pkg = db.get(LmsPackage, it.package_id) if it.package_id else None
    row = item_view(it, pkg)
    row.update(
        {
            "state": _state(att),
            "score": att.score if att else None,
            "body": body,
            "guides": _guides(db, principal, it.task_ids),
            "course": {"id": c.id, "title": c.title},
        }
    )
    return row
