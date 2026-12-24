"""What workers read. No model is reachable from here (invariant 10)."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Path, Query

from app.api.deps import DB, CurrentUser, needs
from app.core.capabilities import Cap
from app.schemas import knowledge as s
from app.schemas.contracts import C1ContextRequest, C2KnowledgeResponse
from app.services import limits
from app.services.knowledge import delivery, events, resolve

router = APIRouter(prefix="/api/knowledge", tags=["knowledge"])
ASK = needs(Cap.KNOWLEDGE_QUERY)
Language = Annotated[str, Query(min_length=2, max_length=8)]


@router.get("/guides", dependencies=ASK)
def library(who: CurrentUser, db: DB, language: Language) -> list[s.LibraryItem]:
    return [s.LibraryItem.model_validate(x) for x in delivery.library(db, who, language)]


@router.get("/guides/{key}", dependencies=ASK)
def read_guide(
    key: Annotated[str, Path(max_length=120)], who: CurrentUser, db: DB, language: Language
) -> C2KnowledgeResponse:
    """Always 200: "not approved in this language" is an answer, not an error."""
    limits.hit(limits.RESOLVE_USER, str(who.user_id))
    me = delivery.reader(db, who)
    reply = delivery.read(db, me, key=key, language=language, request_id=str(uuid.uuid4()))
    events.opened(db, me, key, language, reply)
    return reply


@router.post("/resolve", dependencies=ASK)
def ask(body: C1ContextRequest, who: CurrentUser, db: DB) -> C2KnowledgeResponse:
    """The reply is 200 for every outcome. A caller reads ``outcome`` and ``reason``."""
    limits.hit(limits.RESOLVE_USER, str(who.user_id))
    return resolve.resolve(db, delivery.reader(db, who), body, channel="app")


@router.get("/needs", dependencies=needs(Cap.KNOWLEDGE_READ))
def unanswered(db: DB) -> list[s.NeedOut]:
    """Questions of the last 90 days that got no answer. They do not say who asked."""
    return [s.NeedOut.model_validate(x) for x in events.recent_needs(db)]
