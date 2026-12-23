from __future__ import annotations

import smtplib
import ssl
from email.message import EmailMessage

from app.core.config import get_settings


def _connect() -> smtplib.SMTP:
    s = get_settings()
    client = smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=15)
    if s.smtp_starttls:
        client.starttls(context=ssl.create_default_context())
    if s.smtp_user:
        client.login(s.smtp_user, s.smtp_password.get_secret_value())
    return client


def send_mail(to: str, subject: str, body: str, *, message_id: str) -> None:
    message = EmailMessage()
    message["From"], message["To"], message["Subject"] = get_settings().smtp_from, to, subject
    message["Message-ID"] = f"<{message_id}@swift-platform>"  # a retry is recognisably the same
    message.set_content(body)
    with _connect() as client:
        client.send_message(message)


def smtp_ready() -> bool:
    if not get_settings().smtp_host:
        return False
    try:
        with _connect() as client:
            return client.noop()[0] == 250
    except (OSError, smtplib.SMTPException):
        return False
