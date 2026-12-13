# ruff: noqa: E501
"""Scheduled reminders: due soon, overdue, certificates running out, and the weekly manager
summary. Everything is keyed so running the job twice never sends the same message twice."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import (
    LmsCertificate,
    LmsCourse,
    LmsCourseStatus,
    LmsEnrolment,
    Organisation,
    OrgKind,
    User,
    utcnow,
)
from app.services import mail
from app.services.lms import reports, tracking

DEFAULTS: dict[str, Any] = {
    "enabled": True,
    "due_soon_days": 3,
    "overdue_every_days": 3,
    "expiry_days": 30,
    "digest": True,
    "digest_weekday": 0,  # Monday
}


def settings_for(org: Organisation) -> dict[str, Any]:
    stored = (org.settings or {}).get("reminders", {})
    return {**DEFAULTS, **{k: v for k, v in stored.items() if k in DEFAULTS}}


def _link(path: str) -> str:
    return f"{mail.base_url()}{path}"


def _first_name(u: User) -> str:
    return (u.display_name or "there").split(" ")[0]


def _learner_mail(
    db: Session,
    org: Organisation,
    u: User,
    *,
    kind: str,
    subject: str,
    heading: str,
    lines: list[str],
    dedupe: str,
    path: str,
) -> bool:
    if not u.email:
        return False
    text = "\n\n".join([f"Hello {_first_name(u)},", *lines, f"Open it here: {_link(path)}"])
    row = mail.queue(
        db,
        tenant_id=org.key,
        user_id=u.id,
        kind=kind,
        to=u.email,
        subject=subject,
        text=text,
        html_body=mail.render_html(
            org, heading, [f"Hello {_first_name(u)},", *lines], ("Open the course", _link(path))
        ),
        dedupe=dedupe,
    )
    return row is not None


def _date(d: datetime) -> str:
    return f"{d.day} {d.strftime('%b %Y')}"


def run_for_org(
    db: Session, org: Organisation, now: datetime, *, force_digest: bool = False
) -> dict[str, int]:
    cfg = settings_for(org)
    counts = {"due_soon": 0, "overdue": 0, "expiring": 0, "renewals": 0, "digest": 0}
    if not cfg["enabled"]:
        return counts
    rows = db.execute(
        select(LmsEnrolment, LmsCourse, User)
        .join(LmsCourse, LmsCourse.id == LmsEnrolment.course_id)
        .join(User, User.id == LmsEnrolment.user_id)
        .where(
            LmsEnrolment.tenant_id == org.key,
            ~LmsEnrolment.preview,
            LmsEnrolment.status != "completed",
            LmsCourse.status == LmsCourseStatus.PUBLISHED,
            LmsEnrolment.due_at.is_not(None),
            User.active,
        )
    ).all()
    soon = now + timedelta(days=int(cfg["due_soon_days"]))
    every = max(1, int(cfg["overdue_every_days"]))
    for e, c, u in rows:
        path = f"/field/course/{c.id}"
        if now < e.due_at <= soon:
            if _learner_mail(
                db,
                org,
                u,
                kind="due_soon",
                subject=f"Due {_date(e.due_at)}: {c.title}",
                heading="Your course is due soon",
                lines=[
                    f"“{c.title}” is due on {_date(e.due_at)}. You are {e.progress}% through it."
                ],
                dedupe=f"due:{e.id}:{e.cycle}:{e.due_at.date()}",
                path=path,
            ):
                counts["due_soon"] += 1
        elif e.due_at < now:
            late = (now - e.due_at).days
            if _learner_mail(
                db,
                org,
                u,
                kind="overdue",
                subject=f"Overdue: {c.title}",
                heading="Your course is overdue",
                lines=[
                    f"“{c.title}” was due on {_date(e.due_at)}. Please finish it as soon as you can."
                ],
                dedupe=f"overdue:{e.id}:{e.cycle}:{late // every}",
                path=path,
            ):
                counts["overdue"] += 1
    counts.update(_certificates(db, org, now, int(cfg["expiry_days"])))
    if cfg["digest"] and (force_digest or now.weekday() == int(cfg["digest_weekday"])):
        counts["digest"] = _digest(db, org, now, force=force_digest)
    return counts


def _certificates(db: Session, org: Organisation, now: datetime, within: int) -> dict[str, int]:
    out = {"expiring": 0, "renewals": 0}
    rows = db.execute(
        select(LmsCertificate, LmsEnrolment, LmsCourse, User)
        .join(LmsEnrolment, LmsEnrolment.id == LmsCertificate.enrolment_id)
        .join(LmsCourse, LmsCourse.id == LmsCertificate.course_id)
        .join(User, User.id == LmsEnrolment.user_id)
        .where(
            LmsCertificate.tenant_id == org.key,
            LmsCertificate.expires_at.is_not(None),
            LmsCertificate.expires_at <= now + timedelta(days=within),
            LmsCertificate.cycle == LmsEnrolment.cycle,
            LmsCourse.status == LmsCourseStatus.PUBLISHED,
            User.active,
        )
    ).all()
    for cert, e, c, u in rows:
        # Start the next round now, due when the certificate runs out, so nobody lapses by surprise.
        tracking.renew(db, e)
        out["renewals"] += 1
        state = "ran out" if cert.expires_at <= now else "runs out"
        if _learner_mail(
            db,
            org,
            u,
            kind="expiring",
            subject=f"Renew your certificate: {c.title}",
            heading="Time to renew",
            lines=[
                f"Your certificate for “{c.title}” {state} on {_date(cert.expires_at)}.",
                "Take the course again to renew it.",
            ],
            dedupe=f"exp:{cert.id}",
            path=f"/field/course/{c.id}",
        ):
            out["expiring"] += 1
    return out


def digest_numbers(db: Session, org: Organisation, now: datetime) -> dict[str, Any]:
    ov = reports.overview(db, org.key)
    stuck = reports.stuck(db, org.key, now)
    due = reports.certificates_due(db, org.key, 30)
    return {"overview": ov, "stuck": stuck, "certs": due}


def _digest(db: Session, org: Organisation, now: datetime, *, force: bool) -> int:
    managers = [
        u
        for u in db.scalars(select(User).where(User.tenant_id == org.key, User.active))
        if u.email and set(u.roles or []) & {"client_admin", "learning_lead"}
    ]
    if not managers:
        return 0
    d = digest_numbers(db, org, now)
    ov, stuck, certs = d["overview"], d["stuck"], d["certs"]
    iso = now.isocalendar()
    key = f"{iso.year}-W{iso.week:02d}" + (f"-{now:%H%M%S}" if force else "")
    lines = [
        f"{ov['completion_rate']}% of enrolments are complete ({ov['completed']} of {ov['enrolments']}).",
        f"{ov['overdue']} are overdue and {len(stuck)} people look stuck.",
        f"{len(certs)} certificates run out in the next 30 days.",
    ]
    if stuck:
        lines.append(
            "Needs attention: "
            + "; ".join(f"{r['learner']} ({r['course']})" for r in stuck[:5])
            + "."
        )
    sent = 0
    for m in managers:
        row = mail.queue(
            db,
            tenant_id=org.key,
            user_id=m.id,
            kind="digest",
            to=m.email or "",
            subject=f"Weekly learning summary: {org.short_name or org.name}",
            text="\n\n".join(
                [f"Hello {_first_name(m)},", *lines, f"Details: {_link('/learning')}"]
            ),
            html_body=mail.render_html(
                org,
                "Your weekly learning summary",
                [f"Hello {_first_name(m)},", *lines],
                ("Open Learning", _link("/learning")),
            ),
            dedupe=f"digest:{key}:{m.id}",
        )
        sent += 1 if row else 0
    return sent


def nudge(db: Session, org: Organisation, e: LmsEnrolment, now: datetime) -> bool:
    """A manager's one-off reminder to a learner. At most one a day per enrolment."""
    u = db.get(User, e.user_id)
    c = db.get(LmsCourse, e.course_id)
    if u is None or c is None:
        return False
    return _learner_mail(
        db,
        org,
        u,
        kind="nudge",
        subject=f"A reminder about “{c.title}”",
        heading="A reminder from your manager",
        lines=[
            f"Your manager asked us to remind you about “{c.title}”. You are {e.progress}% through it."
        ],
        dedupe=f"nudge:{e.id}:{now.date()}",
        path=f"/field/course/{c.id}",
    )


def run_all(db: Session, now: datetime | None = None) -> dict[str, Any]:
    now = now or utcnow()
    totals: dict[str, int] = {}
    orgs = db.scalars(
        select(Organisation).where(Organisation.kind == OrgKind.CLIENT, Organisation.active)
    ).all()
    for org in orgs:
        for k, v in run_for_org(db, org, now).items():
            totals[k] = totals.get(k, 0) + v
    delivered = mail.deliver(db)
    return {"organisations": len(orgs), **totals, **delivered}
