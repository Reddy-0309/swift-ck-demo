"""Events for a client's own systems: signed, retried, and never sent into a private network."""

from __future__ import annotations

import base64
import secrets
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from app.adapters import outbound
from app.adapters.outbound import OutboundError
from app.adapters.webhook import ADAPTERS, Event
from app.core import audit
from app.core.db import TenantSession
from app.core.errors import Conflict, Invalid, NotFound
from app.core.principal import Principal
from app.core.security import seal, unseal, utcnow
from app.jobs.queue import Backoff, enqueue
from app.models import Webhook, WebhookDelivery
from app.repositories import integrations as repo
from app.repositories import rows
from app.schemas import integrations as i
from app.services import auth

KEEP = timedelta(days=30)
MAX = 10


def emit(db: TenantSession, event: str, **data: str | int | None) -> None:
    """In the transaction of what happened: if that fails, nothing is sent."""
    for hook in repo.webhooks(db, event=event):
        _queue(db, hook, event, data)


def _queue(db: TenantSession, hook: Webhook, event: str, data: dict[str, Any]) -> None:
    row = WebhookDelivery(
        id=uuid.uuid4(), tenant_id=db.tenant_id, webhook_id=hook.id, event=event, data=data,
        created_at=utcnow(),
    )  # fmt: skip
    db.add(row)
    db.flush()
    enqueue(db, "webhook.send", delivery_id=str(row.id))


# ---------------------------------------------------------------------------- settings


def check_address(url: str) -> None:
    """Before anything is saved. The address is checked again each time something is sent."""
    try:
        outbound.resolve(url)
    except OutboundError as exc:
        raise Invalid("This address cannot be used", code=f"address_{exc.reason}") from exc


def listing(db: TenantSession) -> list[i.WebhookOut]:
    return [
        i.WebhookOut(
            id=h.id, name=h.name, url=h.url, events=h.events, enabled=h.enabled,
            row_version=h.row_version,
            recent=[i.DeliveryOut.model_validate(d) for d in repo.deliveries(db, h.id, 10)],
        )
        for h in repo.webhooks(db)
    ]  # fmt: skip


def _get(db: TenantSession, webhook_id: uuid.UUID) -> Webhook:
    row = rows.one(db, Webhook, webhook_id, lock=True)
    if row is None:
        raise NotFound("Webhook not found")
    return row


def _event(db: TenantSession, action: str, who: Principal, hook: Webhook, **more: Any) -> None:
    audit.record(
        db, action, entity_type="webhook", entity_id=str(hook.id), actor_ref=who.actor_ref, **more
    )  # fmt: skip


def _secret() -> str:
    return "whsec_" + base64.b64encode(secrets.token_bytes(32)).decode()


def create(db: TenantSession, who: Principal, body: i.WebhookIn) -> i.WebhookMade:
    auth.require_recent(who)
    if len(repo.webhooks(db)) >= MAX:
        raise Conflict("There are too many webhooks already", code="too_many")
    secret = _secret()
    row = Webhook(
        id=uuid.uuid4(), tenant_id=db.tenant_id, name=body.name, url=body.url,
        events=sorted(set(body.events)), enabled=body.enabled, sealed_secret=seal(secret),
        created_by_ref=who.actor_ref,
    )  # fmt: skip
    db.add(row)
    db.flush()
    _event(db, "webhook.changed", who, row, events=row.events, enabled=row.enabled)
    return i.WebhookMade(id=row.id, secret=secret)


def change(db: TenantSession, who: Principal, webhook_id: uuid.UUID, body: i.WebhookIn) -> None:
    row = _get(db, webhook_id)
    if row.row_version != body.row_version:
        raise Conflict("Someone else changed this. Reload and try again.", code="stale")
    if body.url != row.url:
        auth.require_recent(who)
    row.name, row.url, row.enabled = body.name, body.url, body.enabled
    row.events = sorted(set(body.events))
    _event(db, "webhook.changed", who, row, events=row.events, enabled=row.enabled)
    db.flush()


def new_secret(db: TenantSession, who: Principal, webhook_id: uuid.UUID) -> i.WebhookMade:
    auth.require_recent(who)
    row = _get(db, webhook_id)
    secret = _secret()
    row.sealed_secret = seal(secret)
    _event(db, "webhook.key_rotated", who, row)
    return i.WebhookMade(id=row.id, secret=secret)


def remove(db: TenantSession, who: Principal, webhook_id: uuid.UUID) -> None:
    row = _get(db, webhook_id)
    _event(db, "webhook.deleted", who, row)
    db.delete(row)
    db.flush()


def test(db: TenantSession, webhook_id: uuid.UUID) -> None:
    _queue(db, _get(db, webhook_id), "ping", {})


def again(db: TenantSession, delivery_id: uuid.UUID) -> None:
    """The same event with the same id, so a listener that had it already can tell."""
    row = rows.one(db, WebhookDelivery, delivery_id, lock=True)
    if row is None:
        raise NotFound("Delivery not found")
    if row.gave_up_at is None:
        raise Conflict("This delivery is still under way or has arrived", code="not_failed")
    row.gave_up_at, row.attempts, row.problem = None, 0, None
    db.flush()
    enqueue(db, "webhook.send", delivery_id=str(row.id))


# ---------------------------------------------------------------------------- the worker


@dataclass(frozen=True)
class Job:
    url: str
    headers: dict[str, str]
    body: bytes


def job(db: TenantSession, delivery_id: uuid.UUID) -> Job | None:
    row = rows.one(db, WebhookDelivery, delivery_id)
    hook = rows.one(db, Webhook, row.webhook_id) if row else None
    if row is None or hook is None or row.delivered_at or row.gave_up_at or not hook.enabled:
        return None
    event = Event(str(row.id), row.event, db.tenant_id, row.created_at, row.data)
    sent = ADAPTERS[hook.style].write(event, unseal(hook.sealed_secret), int(time.time()))
    return Job(hook.url, sent.headers, sent.body)


def send(work: Job) -> tuple[int | None, str | None]:
    """The status, and a word for what went wrong. The listener's answer is not kept."""
    try:
        answer = outbound.fetch("POST", work.url, headers=work.headers, content=work.body)
    except OutboundError as exc:
        return None, exc.reason
    return answer.status, None if answer.ok else "refused"


def finish(
    db: TenantSession, delivery_id: uuid.UUID, status: int | None, problem: str | None
) -> bool:
    """True if the worker should try again."""
    row = rows.one(db, WebhookDelivery, delivery_id, lock=True)
    if row is None or row.delivered_at:
        return False
    now = utcnow()
    row.attempts, row.status, row.problem = row.attempts + 1, status, problem
    if problem is None:
        row.delivered_at = now
        return False
    # 410 says that nobody listens there any more.
    if status == 410 or row.attempts >= Backoff.max_attempts:
        row.gave_up_at = now
        return False
    return True


def forget_old(db: TenantSession, now: datetime) -> None:
    repo.forget_deliveries(db, now - KEEP)
