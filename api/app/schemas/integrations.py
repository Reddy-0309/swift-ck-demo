from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import Field, StringConstraints

from app.schemas.external import Address
from app.schemas.identity import In, Out, SignInOut, Text

ClientId = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Deployment = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)]
StaffRole = Literal["instructor", "learning_lead"]
EventName = Literal["course.completed", "certificate.issued", "certificate.revoked"]


class PlatformIn(In):
    name: Text
    issuer: Address
    client_id: ClientId
    auth_url: Address
    token_url: Address
    keys_url: Address
    deployments: Annotated[list[Deployment], Field(min_length=1, max_length=50)]
    staff_role: StaffRole | None = None
    enabled: bool = True
    row_version: int = Field(default=0, ge=0)


class PlatformOut(Out):
    id: uuid.UUID
    name: str
    issuer: str
    client_id: str
    auth_url: str
    token_url: str
    keys_url: str
    deployments: list[str]
    staff_role: StaffRole | None
    enabled: bool
    row_version: int


class RosterOut(Out):
    id: uuid.UUID
    platform: str
    title: str
    course: str
    synced_at: datetime | None
    found: int
    added: int
    problem: str | None


class LtiSetup(Out):
    """What the other system's administrator types in there."""

    login_url: str
    launch_url: str
    select_url: str
    keys_url: str
    platforms: list[PlatformOut]
    rosters: list[RosterOut]


class LtiFinish(Out):
    course_id: uuid.UUID
    sign_in: SignInOut


# ---------------------------------------------------------------------------- webhooks


class WebhookIn(In):
    name: Text
    url: Annotated[str, StringConstraints(strip_whitespace=True, min_length=8, max_length=1000)]
    events: Annotated[list[EventName], Field(min_length=1, max_length=10)]
    enabled: bool = True
    row_version: int = Field(default=0, ge=0)


class DeliveryOut(Out):
    id: uuid.UUID
    event: str
    created_at: datetime
    attempts: int
    status: int | None
    problem: str | None
    delivered_at: datetime | None
    gave_up_at: datetime | None


class WebhookOut(Out):
    id: uuid.UUID
    name: str
    url: str
    events: list[EventName]
    enabled: bool
    row_version: int
    recent: list[DeliveryOut]


class WebhookMade(Out):
    id: uuid.UUID
    #: Shown once.
    secret: str
