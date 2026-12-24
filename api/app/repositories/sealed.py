"""Every stored value that is locked with SCK_FERNET_KEY, so that a new key can take over."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

from sqlalchemy import select

from app.core.db import TenantSession
from app.models import (
    HostKey,
    LtiPlatform,
    SsoConnection,
    TotpDevice,
    TrainingSession,
    Webhook,
)

#: Queued mail and sign-in attempts are left out: they are gone within hours.
COLUMNS: tuple[tuple[Any, str], ...] = (
    (TotpDevice, "sealed_secret"),
    (HostKey, "sealed_secret"),
    (TrainingSession, "sealed_secret"),
    (SsoConnection, "sealed_secret"),
    (LtiPlatform, "sealed_key"),
    (Webhook, "sealed_secret"),
)
#: Tables whose sealed values are short-lived.
SHORT_LIVED = {"mail_messages", "sign_in_attempts"}


def every(db: TenantSession) -> Iterator[tuple[Any, str]]:
    for model, column in COLUMNS:
        q = select(model).where(
            model.tenant_id == db.tenant_id, getattr(model, column).is_not(None)
        )
        for row in db.scalars(q):
            yield row, column
