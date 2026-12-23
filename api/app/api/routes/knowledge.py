"""What workers read. No model is reachable from here (invariant 10)."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Path, Query

from app.api.deps import DB, CurrentUser, needs
from app.core.capabilities import Cap
from app.schemas import knowledge as s
from app.schemas.contracts import C2KnowledgeResponse
from app.services.knowledge import delivery

router = APIRouter(
    prefix="/api/knowledge", tags=["knowledge"], dependencies=needs(Cap.KNOWLEDGE_QUERY)
)
Language = Annotated[str, Query(min_length=2, max_length=8)]


@router.get("/guides")
def library(who: CurrentUser, db: DB, language: Language) -> list[s.LibraryItem]:
    return [s.LibraryItem.model_validate(x) for x in delivery.library(db, who, language)]


@router.get("/guides/{key}")
def read_guide(
    key: Annotated[str, Path(max_length=120)], who: CurrentUser, db: DB, language: Language
) -> C2KnowledgeResponse:
    """Always 200: "not approved in this language" is an answer, not an error."""
    return delivery.read(db, who, key=key, language=language, request_id=str(uuid.uuid4()))
