from __future__ import annotations

import re
import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import AfterValidator, ConfigDict, Field, SecretStr, StringConstraints

from app.schemas.identity import In, OrgCode, Out


def _domain(value: str) -> str:
    if not re.fullmatch(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}", value):
        raise ValueError("Enter a domain such as example.com")
    return value


Domain = Annotated[
    str,
    StringConstraints(strip_whitespace=True, to_lower=True, max_length=253),
    AfterValidator(_domain),
]
Address = Annotated[str, StringConstraints(strip_whitespace=True, min_length=8, max_length=500)]


class SsoIn(In):
    issuer: Address
    client_id: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)
    ]
    #: None keeps the secret that is stored. Empty removes it.
    client_secret: SecretStr | None = Field(default=None, max_length=500)
    domains: Annotated[list[Domain], Field(max_length=20)] = Field(default=[])
    create_accounts: bool = False
    enabled: bool = False
    row_version: int = Field(default=0, ge=0)


class SsoOut(Out):
    issuer: str
    client_id: str
    has_secret: bool
    domains: list[str]
    create_accounts: bool
    enabled: bool
    row_version: int


class DirectoryOut(Out):
    """Everything an administrator needs to set up the other side."""

    sso: SsoOut | None
    redirect_uris: list[str]
    scim_url: str
    scim_since: datetime | None
    scim_last_used: datetime | None


class ScimTokenOut(Out):
    #: Shown once.
    token: str


class SsoStart(In):
    org: OrgCode


class SsoOwn(In):
    purpose: Literal["link", "confirm"]


class GoTo(Out):
    url: str


class IdentityOut(Out):
    id: uuid.UUID
    issuer: str
    created_at: datetime


# ---------------------------------------------------------------------------- SCIM 2.0


class Scim(In):
    """Directories send attributes that we do not keep. Those are ignored, not refused."""

    model_config = ConfigDict(extra="ignore", populate_by_name=True)


class ScimName(Scim):
    given: str = Field(default="", alias="givenName", max_length=120)
    family: str = Field(default="", alias="familyName", max_length=120)
    formatted: str = Field(default="", max_length=250)


class ScimEmail(Scim):
    value: str = Field(max_length=254)
    primary: bool = False


class ScimUserIn(Scim):
    user_name: str = Field(alias="userName", min_length=1, max_length=120)
    external_id: str | None = Field(default=None, alias="externalId", max_length=255)
    name: ScimName = ScimName()
    display_name: str = Field(default="", alias="displayName", max_length=250)
    emails: list[ScimEmail] = Field(default=[], max_length=20)
    active: bool = True
    title: str | None = Field(default=None, max_length=64)
    department: str | None = Field(default=None, max_length=120)


class ScimRef(Scim):
    value: uuid.UUID


class ScimGroupIn(Scim):
    display_name: str = Field(alias="displayName", min_length=1, max_length=120)
    external_id: str | None = Field(default=None, alias="externalId", max_length=255)
    members: list[ScimRef] = Field(default=[], max_length=5000)


class ScimOp(Scim):
    op: Annotated[str, StringConstraints(to_lower=True, pattern="^(?i:add|replace|remove)$")]
    path: str | None = Field(default=None, max_length=300)
    value: Any = None


class ScimPatch(Scim):
    operations: list[ScimOp] = Field(alias="Operations", max_length=1000)
