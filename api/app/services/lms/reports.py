"""Learning reports for managers: who has done what, where people get stuck, and whether the
guides linked to a course are being used on the job afterwards."""

from __future__ import annotations

import csv
import io
from collections import defaultdict
from datetime import timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.models import (
    AnalyticsEvent,
    LmsAttempt,
    LmsCertificate,
    LmsCourse,
    LmsCourseStatus,
    LmsEnrolment,
    User,
    utcnow,
)
from app.services.common import pseudonym


def _is_overdue(e: LmsEnrolment, now) -> bool:
    return bool(e.due_at and e.status != "completed" and e.due_at < now)


def _pct(part: int, whole: int) -> int:
    return round(100 * part / whole) if whole else 0


def overview(db: Session, tenant_id: str) -> dict[str, Any]:
    now = utcnow()
    courses = {
        c.id: c
        for c in db.scalars(
            select(LmsCourse)
            .options(selectinload(LmsCourse.items))
            .where(LmsCourse.tenant_id == tenant_id)
        )
    }
    enrolments = db.scalars(
        select(LmsEnrolment).where(LmsEnrolment.tenant_id == tenant_id, ~LmsEnrolment.preview)
    ).all()
    users = {
        u.id: u
        for u in db.scalars(select(User).where(User.id.in_({e.user_id for e in enrolments})))
    }
    done = [e for e in enrolments if e.status == "completed"]
    overdue = [e for e in enrolments if _is_overdue(e, now)]
    scores = [e.score for e in done if e.score is not None]
    per_course = []
    for c in courses.values():
        rows = [e for e in enrolments if e.course_id == c.id]
        cdone = [e for e in rows if e.status == "completed"]
        cs = [e.score for e in cdone if e.score is not None]
        job = on_the_job(db, c, rows, users) if cdone else {"tasks": [], "completers": 0}
        per_course.append(
            {
                "linked_guides": len({t for it in c.items for t in it.task_ids}),
                "guide_use": _pct(job.get("completers_using", 0), job["completers"])
                if job["tasks"] and job["completers"]
                else None,
                "id": c.id,
                "title": c.title,
                "status": c.status.value,
                "steps": len(c.items),
                "enrolled": len(rows),
                "completed": len(cdone),
                "completion_rate": _pct(len(cdone), len(rows)),
                "avg_score": round(sum(cs) / len(cs), 1) if cs else None,
                "overdue": sum(1 for e in rows if _is_overdue(e, now)),
            }
        )
    per_course.sort(key=lambda r: (-r["enrolled"], r["title"]))
    weeks: dict[str, int] = defaultdict(int)
    start = (now - timedelta(weeks=11)).date()
    for e in done:
        if e.completed_at and e.completed_at.date() >= start:
            d = e.completed_at.date()
            weeks[(d - timedelta(days=d.weekday())).isoformat()] += 1
    monday = now.date() - timedelta(days=now.date().weekday())
    trend = []
    for n in range(11, -1, -1):
        key = (monday - timedelta(weeks=n)).isoformat()
        trend.append({"week": key, "completed": weeks.get(key, 0)})
    attention = []
    for e in sorted(overdue, key=lambda x: x.due_at)[:8]:
        u = users.get(e.user_id)
        attention.append(
            {
                "enrolment_id": e.id,
                "learner": u.display_name if u else "Learner",
                "work_role": u.work_role if u else None,
                "course": courses[e.course_id].title if e.course_id in courses else "",
                "due_at": e.due_at,
                "progress": e.progress,
            }
        )
    certs = db.scalars(select(LmsCertificate).where(LmsCertificate.tenant_id == tenant_id)).all()
    return {
        "courses": sum(1 for c in courses.values() if c.status == LmsCourseStatus.PUBLISHED),
        "drafts": sum(1 for c in courses.values() if c.status == LmsCourseStatus.DRAFT),
        "learners": len({e.user_id for e in enrolments}),
        "enrolments": len(enrolments),
        "completed": len(done),
        "in_progress": sum(1 for e in enrolments if e.status == "in_progress"),
        "not_started": sum(1 for e in enrolments if e.status == "not_started"),
        "overdue": len(overdue),
        "completion_rate": _pct(len(done), len(enrolments)),
        "avg_score": round(sum(scores) / len(scores), 1) if scores else None,
        "certificates": len(certs),
        "by_course": per_course,
        "trend": trend,
        "attention": attention,
    }


def course_report(db: Session, course: LmsCourse) -> dict[str, Any]:
    now = utcnow()
    enrolments = db.scalars(
        select(LmsEnrolment).where(LmsEnrolment.course_id == course.id, ~LmsEnrolment.preview)
    ).all()
    users = {
        u.id: u
        for u in db.scalars(select(User).where(User.id.in_({e.user_id for e in enrolments})))
    }
    attempts = db.scalars(
        select(LmsAttempt).where(LmsAttempt.enrolment_id.in_({e.id for e in enrolments}))
    ).all()
    by_item: dict[str, list[LmsAttempt]] = defaultdict(list)
    for a in attempts:
        by_item[a.item_id].append(a)
    items = []
    questions = []
    for it in course.items:
        rows = by_item.get(it.id, [])
        sc = [a.score for a in rows if a.score is not None]
        items.append(
            {
                "id": it.id,
                "title": it.title,
                "kind": it.kind.value,
                "started": len(rows),
                "completed": sum(1 for a in rows if a.status in {"completed", "passed"}),
                "avg_score": round(sum(sc) / len(sc), 1) if sc else None,
                "avg_minutes": round(sum(a.seconds for a in rows) / len(rows) / 60, 1)
                if rows
                else 0,
            }
        )
        if it.kind.value == "quiz":
            for q in it.config.get("questions", []):
                graded = [
                    r for a in rows for r in a.data.get("results", []) if r.get("id") == q["id"]
                ]
                questions.append(
                    {
                        "item": it.title,
                        "id": q["id"],
                        "prompt": q["prompt"],
                        "answered": len(graded),
                        "correct_rate": _pct(sum(1 for r in graded if r["correct"]), len(graded)),
                    }
                )
    learners = []
    for e in sorted(
        enrolments, key=lambda x: users.get(x.user_id).display_name if users.get(x.user_id) else ""
    ):
        u = users.get(e.user_id)
        learners.append(
            {
                "enrolment_id": e.id,
                "user_id": e.user_id,
                "name": u.display_name if u else "Learner",
                "work_role": u.work_role if u else None,
                "status": "overdue" if _is_overdue(e, now) else e.status,
                "progress": e.progress,
                "score": e.score,
                "due_at": e.due_at,
                "completed_at": e.completed_at,
                "last_activity_at": e.last_activity_at,
                "source": e.source,
            }
        )
    return {
        "course": {"id": course.id, "title": course.title},
        "summary": {
            "enrolled": len(enrolments),
            "completed": sum(1 for e in enrolments if e.status == "completed"),
            "overdue": sum(1 for e in enrolments if _is_overdue(e, now)),
        },
        "items": items,
        "questions": sorted(questions, key=lambda q: q["correct_rate"]),
        "learners": learners,
        "on_the_job": on_the_job(db, course, enrolments, users),
    }


def on_the_job(
    db: Session, course: LmsCourse, enrolments: list[LmsEnrolment], users: dict[str, User]
) -> dict[str, Any]:
    """Do people who finished the course look up its linked guides at work? (pseudonymous)"""
    tasks = sorted({t for it in course.items for t in it.task_ids})
    if not tasks:
        return {"tasks": [], "lookups_30d": 0, "completers_using": 0, "completers": 0}
    since = utcnow() - timedelta(days=30)
    events = db.scalars(
        select(AnalyticsEvent).where(
            AnalyticsEvent.tenant_id == course.tenant_id,
            AnalyticsEvent.event_name == "knowledge.viewed",
            AnalyticsEvent.task_id.in_(tasks),
            AnalyticsEvent.occurred_at >= since,
        )
    ).all()
    completers = {pseudonym(e.user_id) for e in enrolments if e.status == "completed"}
    actors = {ev.actor for ev in events}
    return {
        "tasks": tasks,
        "lookups_30d": len(events),
        "completers": len(completers),
        "completers_using": len(completers & actors),
    }


def learner_csv(report: dict[str, Any]) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(
        [
            "Learner",
            "Work role",
            "Status",
            "Progress %",
            "Score %",
            "Due",
            "Completed",
            "Last activity",
        ]
    )
    for r in report["learners"]:
        w.writerow(
            [
                r["name"],
                r["work_role"] or "",
                r["status"],
                r["progress"],
                "" if r["score"] is None else r["score"],
                r["due_at"].date().isoformat() if r["due_at"] else "",
                r["completed_at"].date().isoformat() if r["completed_at"] else "",
                r["last_activity_at"].date().isoformat() if r["last_activity_at"] else "",
            ]
        )
    return buf.getvalue()
