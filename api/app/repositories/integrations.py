"""Queries for LTI and webhooks. Each filters by tenant as well as RLS."""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import datetime
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert

from app.core.db import TenantSession
from app.models import LtiGrade, LtiPlatform, LtiRoster, StepProgress, Webhook, WebhookDelivery


def platforms(db: TenantSession) -> Sequence[LtiPlatform]:
    q = select(LtiPlatform).where(LtiPlatform.tenant_id == db.tenant_id)
    return db.scalars(q.order_by(func.lower(LtiPlatform.name), LtiPlatform.id)).all()


def platform_by(db: TenantSession, issuer: str, client_id: str | None) -> Sequence[LtiPlatform]:
    q = select(LtiPlatform).where(
        LtiPlatform.tenant_id == db.tenant_id,
        LtiPlatform.issuer == issuer,
        LtiPlatform.enabled.is_(True),
    )
    if client_id:
        q = q.where(LtiPlatform.client_id == client_id)
    return db.scalars(q).all()


def note_grade(db: TenantSession, row: dict[str, Any]) -> None:
    db.execute(
        insert(LtiGrade)
        .values(id=uuid.uuid4(), tenant_id=db.tenant_id, **row)
        .on_conflict_do_nothing()
    )


def grades(db: TenantSession, enrolment_id: uuid.UUID) -> Sequence[LtiGrade]:
    return db.scalars(
        select(LtiGrade).where(
            LtiGrade.tenant_id == db.tenant_id, LtiGrade.enrolment_id == enrolment_id
        )
    ).all()


def score(db: TenantSession, enrolment_id: uuid.UUID) -> float | None:
    """The average of the best result in each quiz, or None if the course has none."""
    q = select(func.avg(StepProgress.best_score)).where(
        StepProgress.tenant_id == db.tenant_id,
        StepProgress.enrolment_id == enrolment_id,
        StepProgress.best_score.is_not(None),
    )
    best = db.scalar(q)
    return None if best is None else float(best)


def note_roster(db: TenantSession, row: dict[str, Any]) -> None:
    fresh = {k: row[k] for k in ("title", "members_url")}
    db.execute(
        insert(LtiRoster)
        .values(id=uuid.uuid4(), tenant_id=db.tenant_id, found=0, added=0, **row)
        .on_conflict_do_update(
            index_elements=["tenant_id", "platform_id", "context_id", "course_id"], set_=fresh
        )
    )


def rosters(db: TenantSession) -> Sequence[LtiRoster]:
    q = select(LtiRoster).where(LtiRoster.tenant_id == db.tenant_id)
    return db.scalars(q.order_by(func.lower(LtiRoster.title), LtiRoster.id)).all()


# ---------------------------------------------------------------------------- webhooks


def webhooks(db: TenantSession, *, event: str | None = None) -> Sequence[Webhook]:
    q = select(Webhook).where(Webhook.tenant_id == db.tenant_id)
    if event:
        q = q.where(Webhook.enabled.is_(True), Webhook.events.contains([event]))
    return db.scalars(q.order_by(func.lower(Webhook.name), Webhook.id)).all()


def deliveries(db: TenantSession, webhook_id: uuid.UUID, limit: int) -> Sequence[WebhookDelivery]:
    return db.scalars(
        select(WebhookDelivery)
        .where(WebhookDelivery.tenant_id == db.tenant_id, WebhookDelivery.webhook_id == webhook_id)
        .order_by(WebhookDelivery.created_at.desc(), WebhookDelivery.id)
        .limit(limit)
    ).all()


def forget_deliveries(db: TenantSession, before: datetime) -> None:
    db.execute(
        delete(WebhookDelivery).where(
            WebhookDelivery.tenant_id == db.tenant_id, WebhookDelivery.created_at < before
        )
    )
