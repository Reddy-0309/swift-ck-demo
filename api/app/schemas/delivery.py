from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import Field, StringConstraints

from app.schemas.identity import In, Out
from app.schemas.knowledge import Language, RowVersion, Tag

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
Roles = Annotated[list[Tag], Field(max_length=50)]


class HostNew(In):
    name: Name
    work_roles: Roles = Field(default=[])


class HostChange(HostNew):
    row_version: RowVersion
    active: bool


class DeploymentOut(Out):
    package_id: uuid.UUID
    package_name: str
    host_version: str
    reported_at: datetime
    content: str


class HostOut(Out):
    id: uuid.UUID
    name: str
    status: Literal["active", "disabled"]
    work_roles: list[str]
    created_at: datetime
    last_used_at: datetime | None
    row_version: int


class HostListed(HostOut):
    deployments: list[DeploymentOut]


class HostSecrets(Out):
    """The only reply that ever holds these two secrets."""

    host: HostOut
    api_key: str
    claim_secret: str


class PackageOption(Out):
    guide_id: uuid.UUID
    title: str
    languages: list[str]


class PackageNew(In):
    name: Name
    guide_ids: Annotated[list[uuid.UUID], Field(min_length=1, max_length=200)]
    languages: Annotated[list[Language], Field(min_length=1, max_length=12)]
    days: int = Field(default=30, ge=1, le=90)


class PackageStatus(Out):
    package_id: uuid.UUID
    status: Literal["current", "stale", "withdrawn_content"]
    expires_at: datetime
    expired: bool
    key_revoked: bool
    #: False means: stop showing it.
    usable: bool


class PackageOut(PackageStatus):
    name: str
    languages: list[str]
    guides: int
    size: int
    sha256: str
    key_id: str
    issued_at: datetime


class PackageLink(Out):
    url: str


class PublicKeyOut(Out):
    key_id: str
    algorithm: Literal["Ed25519"] = "Ed25519"
    public_key: str
    first_used_at: datetime
    revoked_at: datetime | None


class DeploymentNew(In):
    package_id: uuid.UUID
    host_version: str = Field(min_length=1, max_length=32)
