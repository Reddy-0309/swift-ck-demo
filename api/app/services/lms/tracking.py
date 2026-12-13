"""Enrolments, attempts, progress, quizzes and certificates."""

from __future__ import annotations

import secrets
from datetime import timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.core.errors import Conflict, InvalidState, NotFound, ValidationFailed
from app.core.security import Principal
from app.models import (
    LmsAssignment,
    LmsAttempt,
    LmsCertificate,
    LmsCourse,
    LmsCourseStatus,
    LmsEnrolment,
    LmsGroupMember,
    LmsItem,
    LmsItemKind,
    LmsStatement,
    Organisation,
    User,
    utcnow,
)
from app.services.common import audit

DONE = {"completed", "passed"}


# --------------------------------------------------------------------------- enrolment


def enrol(
    db: Session,
    course: LmsCourse,
    user_id: str,
    *,
    source: str = "manual",
    due_days: int | None = None,
    preview: bool = False,
) -> LmsEnrolment:
    existing = db.scalar(
        select(LmsEnrolment).where(
            LmsEnrolment.course_id == course.id, LmsEnrolment.user_id == user_id
        )
    )
    if existing:
        if due_days is not None and not existing.preview and existing.status != "completed":
            existing.due_at = utcnow() + timedelta(days=due_days)
        return existing
    row = LmsEnrolment(
        tenant_id=course.tenant_id,
        course_id=course.id,
        user_id=user_id,
        source=source,
        preview=preview,
        due_at=utcnow() + timedelta(days=due_days) if due_days else None,
    )
    db.add(row)
    db.flush()
    return row


def audience_users(db: Session, tenant_id: str, audience: str, value: str | None) -> list[User]:
    rows = db.scalars(select(User).where(User.tenant_id == tenant_id, User.active)).all()
    out = [u for u in rows if "worker" in (u.roles or [])]
    if audience == "role":
        out = [u for u in out if u.work_role == value]
    elif audience == "group":
        members = set(
            db.scalars(select(LmsGroupMember.user_id).where(LmsGroupMember.group_id == value))
        )
        out = [u for u in out if u.id in members]
    return out


def apply_assignment(db: Session, course: LmsCourse, rule: LmsAssignment) -> int:
    """Enrol everyone who matches the rule and is not enrolled yet. Returns how many were new."""
    new = 0
    for user in audience_users(db, course.tenant_id, rule.audience, rule.value):
        before = db.scalar(
            select(LmsEnrolment.id).where(
                LmsEnrolment.course_id == course.id, LmsEnrolment.user_id == user.id
            )
        )
        if before is None:
            enrol(db, course, user.id, source="rule", due_days=rule.due_days)
            new += 1
    return new


def sync_rules_for(db: Session, tenant_id: str, user: User) -> None:
    """People who joined after a rule was made get their courses the first time they look."""
    if "worker" not in (user.roles or []):
        return
    groups = set(
        db.scalars(select(LmsGroupMember.group_id).where(LmsGroupMember.user_id == user.id))
    )
    rules = db.execute(
        select(LmsAssignment, LmsCourse)
        .join(LmsCourse, LmsCourse.id == LmsAssignment.course_id)
        .where(LmsAssignment.tenant_id == tenant_id, LmsCourse.status == LmsCourseStatus.PUBLISHED)
    ).all()
    for rule, course in rules:
        if rule.audience == "role" and rule.value != user.work_role:
            continue
        if rule.audience == "group" and rule.value not in groups:
            continue
        enrol(db, course, user.id, source="rule", due_days=rule.due_days)


# --------------------------------------------------------------------------- attempts


def get_attempt(db: Session, enrolment: LmsEnrolment, item: LmsItem) -> LmsAttempt:
    att = db.scalar(
        select(LmsAttempt).where(
            LmsAttempt.enrolment_id == enrolment.id, LmsAttempt.item_id == item.id
        )
    )
    if att is None:
        att = LmsAttempt(
            tenant_id=enrolment.tenant_id,
            enrolment_id=enrolment.id,
            item_id=item.id,
            user_id=enrolment.user_id,
            status="incomplete",
            data={},
        )
        db.add(att)
        db.flush()
    return att


def touch(db: Session, enrolment: LmsEnrolment) -> None:
    now = utcnow()
    enrolment.last_activity_at = now
    if enrolment.started_at is None:
        enrolment.started_at = now
    if enrolment.status == "not_started":
        enrolment.status = "in_progress"


def apply_outcome(
    db: Session, att: LmsAttempt, *, status: str, score: float | None, seconds: int | None = None
) -> None:
    """Record a result on an attempt, then bring the enrolment (and certificate) up to date."""
    now = utcnow()
    att.status = status
    if score is not None:
        att.score = score
    att.passed = True if status == "passed" else (False if status == "failed" else att.passed)
    if seconds is not None:
        att.seconds = seconds
    att.updated_at = now
    if status in DONE and att.completed_at is None:
        att.completed_at = now
    enrolment = db.get(LmsEnrolment, att.enrolment_id)
    if enrolment is not None:
        touch(db, enrolment)
        refresh_enrolment(db, enrolment)


def refresh_enrolment(db: Session, enrolment: LmsEnrolment) -> None:
    course = db.scalar(
        select(LmsCourse)
        .options(selectinload(LmsCourse.items))
        .where(LmsCourse.id == enrolment.course_id)
    )
    if course is None:
        return
    required = [i for i in course.items if i.required]
    attempts = {
        a.item_id: a
        for a in db.scalars(select(LmsAttempt).where(LmsAttempt.enrolment_id == enrolment.id))
    }
    done = [i for i in required if attempts.get(i.id) and attempts[i.id].status in DONE]
    enrolment.progress = round(100 * len(done) / len(required)) if required else 0
    scores = [a.score for a in attempts.values() if a.score is not None]
    enrolment.score = round(sum(scores) / len(scores), 1) if scores else None
    if required and len(done) == len(required):
        if enrolment.status != "completed":
            enrolment.status = "completed"
            enrolment.completed_at = utcnow()
            if course.certificate and not enrolment.preview:
                issue_certificate(db, course, enrolment)
    elif enrolment.status == "completed":
        enrolment.status = "in_progress"  # a step was added after completion
        enrolment.completed_at = None


RENEW_WINDOW_DAYS = 60


def cert_state(expires_at: Any, now: Any = None) -> str:
    """valid | expiring (within the renewal window) | expired | no_expiry"""
    if expires_at is None:
        return "no_expiry"
    now = now or utcnow()
    if expires_at <= now:
        return "expired"
    return "expiring" if expires_at - now <= timedelta(days=RENEW_WINDOW_DAYS) else "valid"


def issue_certificate(db: Session, course: LmsCourse, enrolment: LmsEnrolment) -> LmsCertificate:
    existing = db.scalar(
        select(LmsCertificate).where(
            LmsCertificate.enrolment_id == enrolment.id,
            LmsCertificate.cycle == enrolment.cycle,
        )
    )
    if existing:
        return existing
    user = db.get(User, enrolment.user_id)
    org = db.get(Organisation, course.tenant_id)
    seq = (
        db.scalar(
            select(func.count())
            .select_from(LmsCertificate)
            .where(LmsCertificate.tenant_id == course.tenant_id)
        )
        or 0
    ) + 1
    when = enrolment.completed_at or utcnow()
    prefix = "".join(ch for ch in course.tenant_id.upper() if ch.isalnum())[:4] or "SWFT"
    cert = LmsCertificate(
        tenant_id=course.tenant_id,
        enrolment_id=enrolment.id,
        course_id=course.id,
        user_id=enrolment.user_id,
        number=f"{prefix}-{when.year}-{seq:05d}",
        verify_code=secrets.token_urlsafe(9),
        holder_name=user.display_name if user else "Learner",
        course_title=course.title,
        org_name=org.name if org else course.tenant_id,
        score=enrolment.score,
        issued_at=when,
        cycle=enrolment.cycle,
        expires_at=(
            when + timedelta(days=round(course.valid_months * 30.4375))
            if course.valid_months
            else None
        ),
    )
    db.add(cert)
    db.flush()
    return cert


def renew(db: Session, enrolment: LmsEnrolment) -> LmsEnrolment:
    """Start another round of a completed course. The old certificate stays on record."""
    latest = db.scalar(
        select(LmsCertificate)
        .where(LmsCertificate.enrolment_id == enrolment.id)
        .order_by(LmsCertificate.issued_at.desc())
        .limit(1)
    )
    for att in db.scalars(select(LmsAttempt).where(LmsAttempt.enrolment_id == enrolment.id)):
        db.delete(att)
    now = utcnow()
    enrolment.cycle += 1
    enrolment.status, enrolment.progress, enrolment.score = "not_started", 0, None
    enrolment.started_at = enrolment.completed_at = enrolment.last_activity_at = None
    enrolment.enrolled_at = now
    # The new round is due when the old certificate lapses, or soon if it already has.
    if latest and latest.expires_at and latest.expires_at > now:
        enrolment.due_at = latest.expires_at
    else:
        enrolment.due_at = now + timedelta(days=14)
    db.flush()
    return enrolment


# --------------------------------------------------------------------------- quiz


def public_questions(config: dict) -> list[dict]:
    """Questions as a learner sees them: no answer key."""
    return [
        {
            "id": q["id"],
            "prompt": q["prompt"],
            "multiple": len(q.get("correct", [])) > 1,
            "options": [{"id": o["id"], "text": o["text"]} for o in q.get("options", [])],
        }
        for q in config.get("questions", [])
    ]


def grade_quiz(
    db: Session, course: LmsCourse, item: LmsItem, att: LmsAttempt, answers: dict[str, list[str]]
) -> dict[str, Any]:
    questions = item.config.get("questions", [])
    if not questions:
        raise InvalidState("This quiz has no questions")
    max_tries = item.config.get("max_tries")
    if max_tries and att.tries >= int(max_tries) and att.status != "passed":
        raise Conflict("You have used all attempts for this quiz")
    results = []
    right = 0
    for q in questions:
        chosen = set(answers.get(q["id"], []))
        correct = set(q.get("correct", []))
        ok = chosen == correct
        right += ok
        results.append(
            {
                "id": q["id"],
                "correct": ok,
                "chosen": sorted(chosen),
                "correct_ids": sorted(correct),
                "explanation": q.get("explanation", ""),
            }
        )
    score = round(100 * right / len(questions), 1)
    mark = int(item.config.get("pass_mark") or course.pass_mark)
    passed = score >= mark
    att.tries += 1
    best = max(score, att.score or 0)
    history = [
        *att.data.get("history", [])[-9:],
        {"at": utcnow().isoformat(), "score": score, "answers": answers},
    ]
    att.data = {
        **att.data,
        "answers": answers,
        "results": results,
        "last_score": score,
        "history": history,
    }
    apply_outcome(db, att, status="passed" if passed else "failed", score=best if passed else score)
    return {
        "score": score,
        "passed": passed,
        "pass_mark": mark,
        "right": right,
        "total": len(questions),
        "results": results,
        "tries": att.tries,
        "max_tries": max_tries,
    }


# --------------------------------------------------------------------------- xAPI statements

_VERBS = {"completed": "completed", "passed": "passed", "failed": "failed"}


def record_statement(db: Session, att: LmsAttempt, stmt: dict) -> None:
    verb_id = (stmt.get("verb") or {}).get("id", "")
    db.add(
        LmsStatement(
            tenant_id=att.tenant_id,
            attempt_id=att.id,
            user_id=att.user_id,
            verb=verb_id[:300],
            object_id=str((stmt.get("object") or {}).get("id", ""))[:500],
            statement=stmt,
        )
    )
    key = verb_id.rsplit("/", 1)[-1]
    outcome = _VERBS.get(key)
    result = stmt.get("result") or {}
    scaled = (result.get("score") or {}).get("scaled")
    score = round(float(scaled) * 100, 1) if isinstance(scaled, (int, float)) else None
    if result.get("success") is True:
        outcome = "passed"
    elif result.get("success") is False and outcome != "passed":
        outcome = "failed"
    if outcome is None and result.get("completion") is True:
        outcome = "completed"
    if outcome:
        apply_outcome(db, att, status=outcome, score=score)
    elif att.status == "not_attempted":
        att.status = "incomplete"


# --------------------------------------------------------------------------- lookups


def course_with_items(db: Session, tenant_id: str, course_id: str) -> LmsCourse:
    course = db.scalar(
        select(LmsCourse)
        .options(selectinload(LmsCourse.items))
        .where(LmsCourse.id == course_id, LmsCourse.tenant_id == tenant_id)
        .execution_options(populate_existing=True)
    )
    if course is None:
        raise NotFound("Course not found")
    return course


def item_in_tenant(db: Session, tenant_id: str, item_id: str) -> tuple[LmsItem, LmsCourse]:
    item = db.get(LmsItem, item_id)
    if item is None or item.tenant_id != tenant_id:
        raise NotFound("Step not found")
    course = db.get(LmsCourse, item.course_id)
    assert course is not None
    return item, course


def validate_config(kind: LmsItemKind, config: dict) -> dict:
    """Keep only what each kind understands, and refuse what would break the player."""
    if kind == LmsItemKind.LINK:
        url = str(config.get("url", "")).strip()
        if not url.startswith(("https://", "http://")):
            raise ValidationFailed("Enter a web address that starts with https://")
        return {"url": url, "note": str(config.get("note", ""))[:500]}
    if kind == LmsItemKind.LESSON:
        blocks = []
        for b in config.get("blocks", []):
            t = b.get("type")
            if t in {"heading", "text", "callout"} and str(b.get("text", "")).strip():
                blocks.append({"type": t, "text": str(b["text"])[:4000]})
            elif t == "list" and [x for x in b.get("items", []) if str(x).strip()]:
                blocks.append(
                    {"type": t, "items": [str(x)[:500] for x in b["items"] if str(x).strip()]}
                )
            elif t == "video" and str(b.get("url", "")).startswith(("https://", "http://")):
                blocks.append(
                    {"type": t, "url": b["url"], "caption": str(b.get("caption", ""))[:300]}
                )
        if not blocks:
            raise ValidationFailed("Add at least one block of content to the lesson")
        return {"blocks": blocks}
    if kind == LmsItemKind.QUIZ:
        questions = []
        for i, q in enumerate(config.get("questions", []), 1):
            options = [
                {"id": str(o.get("id") or f"o{n}"), "text": str(o.get("text", "")).strip()[:300]}
                for n, o in enumerate(q.get("options", []), 1)
                if str(o.get("text", "")).strip()
            ]
            correct = [c for c in q.get("correct", []) if c in {o["id"] for o in options}]
            if not str(q.get("prompt", "")).strip():
                raise ValidationFailed(f"Question {i} needs a prompt")
            if len(options) < 2:
                raise ValidationFailed(f"Question {i} needs at least two options")
            if not correct:
                raise ValidationFailed(f"Question {i} needs a correct answer")
            questions.append(
                {
                    "id": str(q.get("id") or f"q{i}"),
                    "prompt": str(q["prompt"]).strip()[:600],
                    "options": options,
                    "correct": correct,
                    "explanation": str(q.get("explanation", ""))[:600],
                }
            )
        if not questions:
            raise ValidationFailed("Add at least one question")
        out: dict[str, Any] = {"questions": questions}
        if config.get("pass_mark"):
            out["pass_mark"] = max(1, min(100, int(config["pass_mark"])))
        if config.get("max_tries"):
            out["max_tries"] = max(1, min(20, int(config["max_tries"])))
        return out
    return {}


def log(
    db: Session, principal: Principal, action: str, entity: str, entity_id: str, **d: Any
) -> None:
    audit(
        db,
        actor=principal,
        tenant_id=principal.tenant_id,
        action=action,
        entity_type=entity,
        entity_id=entity_id,
        **d,
    )
