from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime

from app.core.capabilities import Cap
from app.core.config import SWIFT_TENANT
from app.core.errors import Forbidden


@dataclass(frozen=True)
class Principal:
    user_id: uuid.UUID
    actor_ref: str
    display_name: str
    home_tenant: str
    tenant_id: str  # the organisation this request works in
    session_id: uuid.UUID
    roles: tuple[str, ...]
    caps: frozenset[Cap]
    authenticated_at: datetime
    synthetic: bool = False
    mfa: bool = False  # this session was opened with a second factor
    working_in: str | None = None  # the client this session has open, if any

    @property
    def is_swift(self) -> bool:
        return self.home_tenant == SWIFT_TENANT

    @property
    def is_home(self) -> bool:
        return self.home_tenant == self.tenant_id

    def require(self, *caps: Cap) -> None:
        if not any(c in self.caps for c in caps):
            raise Forbidden("You do not have permission to do this", code="missing_capability")
