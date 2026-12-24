"""C5 events and unanswered questions. Both are written in the transaction of the request."""

from __future__ import annotations

import re
import uuid
from collections.abc import Sequence
from datetime import timedelta

from app.core.db import TenantSession
from app.core.security import utcnow
from app.models import KnowledgeEvent, KnowledgeNeed
from app.repositories import delivery as repo
from app.schemas.contracts import (
    C1ContextRequest,
    C2KnowledgeResponse,
    C5AnalyticsEvent,
    EventName,
    Outcome,
)
from app.services.knowledge.delivery import Reader

NAMES: dict[Outcome, EventName] = {
    Outcome.ANSWER: "knowledge.viewed",
    Outcome.ABSTAIN: "knowledge.abstained",
    Outcome.NEED_CONTEXT: "knowledge.need_context",
    Outcome.NOT_PERMITTED: "knowledge.not_permitted",
}
KEYS = (
    "task_id", "situation_code", "equipment_model", "asset_id", "zone_id", "workflow_state",
    "screen_id", "host_app_id", "host_version",
)  # fmt: skip
_PRIVATE = re.compile(r"\S+@\S+|https?://\S+|www\.\S+|\+?\d(?:[\s().-]*\d){5,}", re.IGNORECASE)


def mask(question: str) -> str:
    """Takes out what usually identifies a person. Names cannot be found this way."""
    return _PRIVATE.sub("…", question)[:500]


def record(
    db: TenantSession,
    reader: Reader,
    request: C1ContextRequest,
    reply: C2KnowledgeResponse,
    *,
    channel: str,
) -> None:
    if reader.minor:
        return
    now = utcnow()
    context = {k: v for k in KEYS if (v := getattr(request, k))}
    context["asked"] = "question" if request.query else "keys"
    # Built as the contract first, so a row that would break C5 is never stored.
    event = C5AnalyticsEvent(
        schema_version="1.0",
        event_name=NAMES[reply.outcome],
        event_id=str(uuid.uuid4()),
        tenant=db.tenant_id,
        actor=reader.actor,
        timestamp=now,
        channel=channel,
        context=context,
        object_id=reply.object_id,
        object_version=reply.object_version,
        language=request.language,
        outcome=reply.outcome,
    )
    _store(db, event, reply)
    if reply.outcome is Outcome.ANSWER or reply.reason_detail == "tenant_mismatch":
        return
    assert reply.reason
    db.add(
        KnowledgeNeed(
            id=uuid.uuid4(),
            tenant_id=db.tenant_id,
            at=now,
            language=request.language,
            channel=channel,
            reason=reply.reason,
            reason_detail=reply.reason_detail,
            context=context,
            question=mask(request.query) if request.query else None,
        )
    )
    db.flush()


def opened(
    db: TenantSession, reader: Reader, key: str, language: str, reply: C2KnowledgeResponse
) -> None:
    """A guide opened by its key, from the list or from a link."""
    if reader.minor:
        return
    event = C5AnalyticsEvent(
        schema_version="1.0",
        event_name=NAMES[reply.outcome],
        event_id=str(uuid.uuid4()),
        tenant=db.tenant_id,
        actor=reader.actor,
        timestamp=utcnow(),
        channel="app",
        context={"asked": "guide", "guide": key[:64]},
        object_id=reply.object_id,
        object_version=reply.object_version,
        language=language,
        outcome=reply.outcome,
    )
    _store(db, event, reply)


def _store(db: TenantSession, e: C5AnalyticsEvent, reply: C2KnowledgeResponse) -> None:
    db.add(
        KnowledgeEvent(
            id=uuid.UUID(e.event_id),
            tenant_id=e.tenant,
            schema_version=e.schema_version,
            event_name=e.event_name,
            actor=e.actor,
            at=e.timestamp,
            channel=e.channel,
            context=e.context,
            object_id=e.object_id,
            object_version=e.object_version,
            language=e.language,
            outcome=e.outcome,
            reason=reply.reason,
            reason_detail=reply.reason_detail,
        )
    )
    db.flush()


def recent_needs(db: TenantSession) -> Sequence[KnowledgeNeed]:
    return repo.needs(db, utcnow() - timedelta(days=90))


def forget_old(db: TenantSession) -> None:
    """Events themselves go with the retention run, which a person approved."""
    # Claims are refused by their own expiry long before this, so an hour is ample.
    repo.forget_claims(db, utcnow() - timedelta(hours=1))
