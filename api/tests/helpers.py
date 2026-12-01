from __future__ import annotations

import uuid

from sqlalchemy.orm import Session

from app.core.config import CONTRACT_VERSION
from app.schemas.contracts import C1ContextRequest, C2KnowledgeResponse
from app.seed import TENANT
from app.services import delivery
from tests.conftest import principal


def ask(db: Session, username: str, **context) -> C2KnowledgeResponse:
    fields = {
        "contract_version": CONTRACT_VERSION,
        "tenant_id": TENANT,
        "request_id": uuid.uuid4().hex,
        "host_app_id": "tests",
        "host_version": "1",
        "language": "en",
    }
    fields.update(context)
    response = delivery.resolve(db, principal(db, username), C1ContextRequest(**fields))
    db.flush()
    return response
