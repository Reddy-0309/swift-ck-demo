# ruff: noqa: E501
"""Email: queue messages, then send them (or just keep them, in the demonstration outbox)."""

from __future__ import annotations

import html
import smtplib
import ssl
from email.message import EmailMessage

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models import LmsNotification, Organisation, utcnow


def base_url() -> str:
    s = get_settings()
    return (s.public_url or (s.cors_origins[0] if s.cors_origins else "")).rstrip("/")


def render_html(
    org: Organisation | None, heading: str, paragraphs: list[str], link: tuple[str, str] | None
) -> str:
    colour = org.colour if org and org.colour else "#1f4f99"
    name = html.escape(org.name if org else "Swift Knowledge")
    body = "".join(f"<p style='margin:0 0 14px'>{html.escape(p)}</p>" for p in paragraphs)
    button = ""
    if link:
        label, url = link
        button = (
            f"<p style='margin:22px 0'><a href='{html.escape(url)}' style='background:{colour};"
            "color:#fff;padding:11px 18px;border-radius:6px;text-decoration:none;"
            f"font-weight:600'>{html.escape(label)}</a></p>"
        )
    return (
        '<div style="font-family:Arial,sans-serif;color:#1b2430;max-width:560px;margin:auto">'
        f"<div style='border-top:4px solid {colour};padding-top:14px;font-size:13px;color:#59657a'>{name}</div>"
        f"<h2 style='font-size:20px;margin:10px 0 16px'>{html.escape(heading)}</h2>{body}{button}"
        "<p style='font-size:12px;color:#7a8497;margin-top:28px'>"
        "Sent by Swift Knowledge. All names in the demonstration are fictional.</p></div>"
    )


def queue(
    db: Session,
    *,
    tenant_id: str,
    user_id: str | None,
    kind: str,
    to: str,
    subject: str,
    text: str,
    html_body: str = "",
    dedupe: str,
) -> LmsNotification | None:
    """Add a message unless one with the same key already exists. Returns it, or None."""
    if db.scalar(
        select(LmsNotification.id).where(
            LmsNotification.tenant_id == tenant_id, LmsNotification.dedupe_key == dedupe
        )
    ):
        return None
    row = LmsNotification(
        tenant_id=tenant_id,
        user_id=user_id,
        kind=kind,
        to_email=to[:200],
        subject=subject[:300],
        body=text,
        html=html_body,
        dedupe_key=dedupe[:200],
    )
    try:
        with db.begin_nested():
            db.add(row)
            db.flush()
    except IntegrityError:
        return None
    return row


def _send_smtp(row: LmsNotification) -> None:
    s = get_settings()
    msg = EmailMessage()
    msg["From"] = s.smtp_from
    msg["To"] = row.to_email
    msg["Subject"] = row.subject
    msg.set_content(row.body)
    if row.html:
        msg.add_alternative(row.html, subtype="html")
    with smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=15) as smtp:
        if s.smtp_starttls:
            smtp.starttls(context=ssl.create_default_context())
        if s.smtp_user:
            smtp.login(s.smtp_user, s.smtp_password)
        smtp.send_message(msg)


def deliver(db: Session, limit: int = 100, tenant_id: str | None = None) -> dict[str, int]:
    """Send what is queued. With the demonstration backend, messages are only recorded."""
    s = get_settings()
    q = select(LmsNotification).where(LmsNotification.status == "queued")
    if tenant_id:
        q = q.where(LmsNotification.tenant_id == tenant_id)
    rows = db.scalars(q.order_by(LmsNotification.created_at).limit(limit)).all()
    sent = failed = recorded = 0
    for row in rows:
        if s.mail_backend == "outbox" or not s.smtp_host:
            row.status = "recorded"
            recorded += 1
            continue
        try:
            _send_smtp(row)
            row.status, row.sent_at, row.error = "sent", utcnow(), ""
            sent += 1
        except (OSError, smtplib.SMTPException) as exc:
            row.status, row.error = "failed", str(exc)[:290]
            failed += 1
    return {"sent": sent, "recorded": recorded, "failed": failed}


def retry_failed(db: Session, tenant_id: str) -> int:
    rows = db.scalars(
        select(LmsNotification).where(
            LmsNotification.tenant_id == tenant_id, LmsNotification.status == "failed"
        )
    ).all()
    for r in rows:
        r.status = "queued"
    return len(rows)
