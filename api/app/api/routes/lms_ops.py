"""Running the learning programme: reminders and email, branding, people import, and the
reports that tell a manager who needs help."""

from __future__ import annotations

import base64
import binascii
import hmac
import re
from typing import Annotated, Any

from fastapi import APIRouter, File, Form, Header, Response, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.api.deps import DB, CurrentPrincipal, requires
from app.api.routes.sources import read_upload
from app.core.config import get_settings
from app.core.errors import Forbidden, InvalidState, NotFound, ValidationFailed
from app.core.security import Capability
from app.models import (
    LmsCertificate,
    LmsEnrolment,
    LmsNotification,
    Organisation,
    utcnow,
)
from app.services import mail, people_import
from app.services.common import audit
from app.services.lms import reminders, reports, tracking

router = APIRouter(tags=["learning"])
manage = requires(Capability.LMS_MANAGE)
report = requires(Capability.LMS_REPORT)
people_admin = requires(Capability.USER_MANAGE)


def _org(db: DB, tenant_id: str) -> Organisation:
    org = db.get(Organisation, tenant_id)
    if org is None:
        raise NotFound("Organisation not found")
    return org


# =========================================================================== settings and brand


class RemindersIn(BaseModel):
    enabled: bool = True
    due_soon_days: int = Field(default=3, ge=1, le=30)
    overdue_every_days: int = Field(default=3, ge=1, le=30)
    expiry_days: int = Field(default=30, ge=7, le=120)
    digest: bool = True
    digest_weekday: int = Field(default=0, ge=0, le=6)


class BrandIn(BaseModel):
    colour: str | None = None
    logo: str | None = None  # a data: URI; empty string removes it
    short_name: str | None = Field(default=None, max_length=100)


_HEX = re.compile(r"^#[0-9a-fA-F]{6}$")
MAX_LOGO_BYTES = 200 * 1024


def _luminance(hex_colour: str) -> float:
    def chan(v: int) -> float:
        x = v / 255
        return x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4

    r, g, b = (int(hex_colour[i : i + 2], 16) for i in (1, 3, 5))
    return 0.2126 * chan(r) + 0.7152 * chan(g) + 0.0722 * chan(b)


def contrast_with_white(hex_colour: str) -> float:
    return 1.05 / (_luminance(hex_colour) + 0.05)


def _check_logo(uri: str) -> str:
    m = re.fullmatch(r"data:image/(png|jpeg|webp);base64,([A-Za-z0-9+/=]+)", uri)
    if not m:
        raise ValidationFailed("The logo must be a PNG, JPEG or WebP image")
    try:
        raw = base64.b64decode(m.group(2), validate=True)
    except binascii.Error as exc:
        raise ValidationFailed("The logo image could not be read") from exc
    if len(raw) > MAX_LOGO_BYTES:
        raise ValidationFailed("The logo must be under 200 KB")
    return uri


def brand_of(org: Organisation | None) -> dict[str, Any]:
    return {
        "name": org.name if org else "",
        "short_name": org.short_name if org else "",
        "colour": org.colour if org else "#1f4f99",
        "logo": org.logo if org else None,
    }


@router.get("/lms/settings", dependencies=[manage])
def get_settings_view(db: DB, principal: CurrentPrincipal) -> dict:
    org = _org(db, principal.tenant_id)
    s = get_settings()
    return {
        "reminders": reminders.settings_for(org),
        "brand": brand_of(org),
        "mail": {
            "backend": s.mail_backend if s.smtp_host else "outbox",
            "sends_real_email": bool(s.mail_backend == "smtp" and s.smtp_host),
        },
    }


@router.put("/lms/settings/reminders", dependencies=[manage])
def put_reminders(body: RemindersIn, db: DB, principal: CurrentPrincipal) -> dict:
    org = _org(db, principal.tenant_id)
    org.settings = {**(org.settings or {}), "reminders": body.model_dump()}
    audit(
        db,
        actor=principal,
        tenant_id=org.key,
        action="lms.reminders_updated",
        entity_type="organisation",
        entity_id=org.key,
    )
    db.commit()
    return reminders.settings_for(org)


@router.put("/lms/settings/brand", dependencies=[manage])
def put_brand(body: BrandIn, db: DB, principal: CurrentPrincipal) -> dict:
    org = _org(db, principal.tenant_id)
    if body.colour is not None:
        if not _HEX.match(body.colour):
            raise ValidationFailed("Enter the colour as six hexadecimal digits, like #1f4f99")
        ratio = contrast_with_white(body.colour)
        if ratio < 4.5:
            raise ValidationFailed(
                f"That colour is too light for white text (contrast {ratio:.1f}:1, "
                "needs at least 4.5:1). Pick a darker one."
            )
        org.colour = body.colour.lower()
    if body.logo is not None:
        org.logo = _check_logo(body.logo) if body.logo else None
    if body.short_name:
        org.short_name = body.short_name.strip()
    audit(
        db,
        actor=principal,
        tenant_id=org.key,
        action="lms.brand_updated",
        entity_type="organisation",
        entity_id=org.key,
    )
    db.commit()
    return brand_of(org)


# =========================================================================== email


@router.get("/lms/notifications", dependencies=[manage])
def list_notifications(db: DB, principal: CurrentPrincipal, limit: int = 60) -> dict:
    rows = db.scalars(
        select(LmsNotification)
        .where(LmsNotification.tenant_id == principal.tenant_id)
        .order_by(LmsNotification.created_at.desc())
        .limit(min(max(limit, 1), 200))
    ).all()
    return {
        "messages": [
            {
                "id": n.id,
                "kind": n.kind,
                "to": n.to_email,
                "subject": n.subject,
                "body": n.body,
                "status": n.status,
                "error": n.error,
                "created_at": n.created_at,
                "sent_at": n.sent_at,
            }
            for n in rows
        ]
    }


class RunIn(BaseModel):
    digest: bool = False


@router.post("/lms/notifications/run", dependencies=[manage])
def run_now(body: RunIn, db: DB, principal: CurrentPrincipal) -> dict:
    """Send due reminders for this organisation now (and the weekly summary, if asked)."""
    org = _org(db, principal.tenant_id)
    counts = reminders.run_for_org(db, org, utcnow(), force_digest=body.digest)
    counts.update(mail.deliver(db, tenant_id=org.key))
    db.commit()
    return counts


@router.post("/lms/notifications/retry", dependencies=[manage])
def retry(db: DB, principal: CurrentPrincipal) -> dict:
    n = mail.retry_failed(db, principal.tenant_id)
    result = mail.deliver(db, tenant_id=principal.tenant_id)
    db.commit()
    return {"retried": n, **result}


@router.post("/lms/enrolments/{enrolment_id}/nudge", dependencies=[manage])
def nudge(enrolment_id: str, db: DB, principal: CurrentPrincipal) -> dict:
    e = db.get(LmsEnrolment, enrolment_id)
    if e is None or e.tenant_id != principal.tenant_id:
        raise NotFound("Enrolment not found")
    org = _org(db, principal.tenant_id)
    queued = reminders.nudge(db, org, e, utcnow())
    mail.deliver(db, tenant_id=org.key)
    db.commit()
    if not queued:
        raise InvalidState("Already reminded today, or this person has no email address")
    return {"sent": True}


@router.get("/jobs/run", include_in_schema=False)  # Vercel Cron makes GET calls
@router.post("/jobs/run")
def run_jobs(db: DB, authorization: Annotated[str, Header()] = "") -> dict:
    """For a scheduler. Sends reminders and summaries for every organisation.

    Needs ``SCK_CRON_SECRET`` as a bearer token, except in the demonstration deployment (demo
    sign-in on), where the call is open. Running it twice in a row sends nothing twice.
    """
    s = get_settings()
    if s.cron_secret:
        given = authorization.removeprefix("Bearer ").strip()
        if not hmac.compare_digest(given, s.cron_secret):
            raise Forbidden("The job token is wrong")
    elif not s.demo_login:
        raise Forbidden("Scheduled jobs are not enabled")
    out = reminders.run_all(db)
    db.commit()
    return out


# =========================================================================== renewal


@router.post("/lms/enrolments/{enrolment_id}/renew", dependencies=[manage])
def renew(enrolment_id: str, db: DB, principal: CurrentPrincipal) -> dict:
    e = db.get(LmsEnrolment, enrolment_id)
    if e is None or e.tenant_id != principal.tenant_id:
        raise NotFound("Enrolment not found")
    if e.status != "completed":
        raise InvalidState("Only a finished course can be renewed")
    tracking.renew(db, e)
    tracking.log(db, principal, "lms.renewed", "lms_course", e.course_id)
    db.commit()
    return {"status": e.status, "cycle": e.cycle}


@router.post("/learn/courses/{course_id}/renew")
def renew_mine(course_id: str, db: DB, principal: CurrentPrincipal) -> dict:
    e = db.scalar(
        select(LmsEnrolment).where(
            LmsEnrolment.course_id == course_id,
            LmsEnrolment.user_id == principal.user_id,
            LmsEnrolment.tenant_id == principal.tenant_id,
        )
    )
    if e is None:
        raise NotFound("You are not enrolled in this course")
    cert = db.scalar(
        select(LmsCertificate)
        .where(LmsCertificate.enrolment_id == e.id)
        .order_by(LmsCertificate.issued_at.desc())
        .limit(1)
    )
    if e.status != "completed" or cert is None or cert.expires_at is None:
        raise InvalidState("This course has nothing to renew yet")
    if tracking.cert_state(cert.expires_at) == "valid":
        raise InvalidState("Your certificate is not due for renewal yet")
    tracking.renew(db, e)
    db.commit()
    return {"renewed": True}


# =========================================================================== reports


@router.get("/lms/reports/stuck", dependencies=[report])
def stuck(db: DB, principal: CurrentPrincipal) -> dict:
    rows = reports.stuck(db, principal.tenant_id)
    counts: dict[str, int] = {}
    for r in rows:
        counts[r["reason"]] = counts.get(r["reason"], 0) + 1
    return {"people": rows, "counts": counts}


@router.get("/lms/reports/certificates", dependencies=[report])
def certificates(db: DB, principal: CurrentPrincipal, days: int = 90) -> dict:
    return {"certificates": reports.certificates_due(db, principal.tenant_id, min(days, 365))}


@router.get("/lms/reports/courses/{course_id}/questions", dependencies=[report])
def question_report(course_id: str, db: DB, principal: CurrentPrincipal) -> dict:
    course = tracking.course_with_items(db, principal.tenant_id, course_id)
    return {"questions": reports.course_report(db, course)["questions"]}


# =========================================================================== people import


@router.get("/lms/people/template.csv", dependencies=[people_admin])
def import_template() -> Response:
    return Response(
        people_import.TEMPLATE,
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="people-template.csv"'},
    )


@router.post("/lms/people/import", dependencies=[people_admin])
async def import_people(
    db: DB,
    principal: CurrentPrincipal,
    file: Annotated[UploadFile, File()],
    dry_run: Annotated[bool, Form()] = True,
) -> dict:
    """Preview (``dry_run``) or apply a CSV of people. Existing people are matched by email or
    username and updated; new people get a temporary password, shown once."""
    rows = people_import.parse(await read_upload(file))
    plan = people_import.plan(
        db, principal.tenant_id, rows, allowed_roles=people_import.CLIENT_ROLES
    )
    summary = {
        "create": sum(1 for r in plan if r["action"] == "create"),
        "update": sum(1 for r in plan if r["action"] == "update"),
        "error": sum(1 for r in plan if r["action"] == "error"),
    }
    if dry_run:
        return {"dry_run": True, "summary": summary, "rows": plan}
    if summary["error"]:
        raise ValidationFailed(
            "Fix the rows marked as errors first, or remove them and upload again"
        )
    result = people_import.apply(db, principal.tenant_id, plan)
    for u in result["users"]:
        tracking.sync_rules_for(db, principal.tenant_id, u)
    audit(
        db,
        actor=principal,
        tenant_id=principal.tenant_id,
        action="people.imported",
        entity_type="organisation",
        entity_id=principal.tenant_id,
        created=len(result["created"]),
        updated=result["updated"],
    )
    db.commit()
    return {
        "dry_run": False,
        "summary": summary,
        "created": result["created"],
        "updated": result["updated"],
    }
