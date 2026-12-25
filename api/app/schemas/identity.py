from __future__ import annotations

import re
import uuid
from datetime import date, datetime
from typing import Annotated, Any, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, SecretStr, StringConstraints


class In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Out(BaseModel):
    model_config = ConfigDict(from_attributes=True)


def _email(value: str) -> str:
    if not re.fullmatch(r"[^@\s<>\",;]+@[^@\s<>\",;]+\.[^@\s<>\",;]+", value):
        raise ValueError("Enter a valid email address")
    return value


def _printable(value: str) -> str:
    if any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise ValueError("Control characters are not allowed")
    return value


Text = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=120),
    AfterValidator(_printable),
]
Email = Annotated[
    str, StringConstraints(strip_whitespace=True, max_length=254), AfterValidator(_email)
]
OrgCode = Annotated[str, StringConstraints(strip_whitespace=True, to_lower=True, max_length=63)]
Login = Text
Code = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)]
Password = Annotated[SecretStr, Field(min_length=1, max_length=256)]
Roles = Annotated[list[str], Field(max_length=20)]
Languages = Annotated[list[str], Field(max_length=20)]


# ------------------------------------------------------------------ sign-in


class SignIn(In):
    org: OrgCode
    login: Login
    password: Password


class TokenOut(Out):
    access_token: str
    expires_in: int
    recovery_codes: list[str] = []


class SignInOut(Out):
    step: Literal["done", "mfa", "mfa_enrol"]
    challenge: str | None = None
    token: TokenOut | None = None


class Challenge(In):
    challenge: str = Field(max_length=2000)


class ChallengeCode(Challenge):
    code: Code


class EnrolOut(Out):
    secret: str
    otpauth_url: str


class ChallengeOut(Out):
    challenge: str


class Forgot(In):
    org: OrgCode
    login: Login


class Activate(In):
    org: OrgCode
    login: Login
    code: Code
    password: Password


# ------------------------------------------------------------------ own account


class OrgOut(Out):
    id: str
    kind: str
    name: str
    region: str
    timezone: str
    default_language: str
    active: bool
    brand_colour: str
    mfa_roles: list[str]
    single_session: bool
    synthetic: bool
    available_roles: list[str]
    row_version: int


class MeOut(Out):
    id: uuid.UUID
    display_name: str
    login_id: str
    language: str
    roles: list[str]
    capabilities: list[str]
    is_swift: bool
    mfa_enrolled: bool
    mfa_required: bool
    #: Until when this person can still sign in without an authenticator.
    mfa_due_at: datetime | None
    #: False for somebody who signs in only at their organisation.
    has_password: bool
    org: OrgOut
    #: The client that this session has open. A reloaded page returns to it.
    working_in: str | None


class MeChange(In):
    language: str = Field(max_length=8)


class PasswordChange(In):
    current: Password
    new: Password


class Reauth(In):
    password: Password
    code: str = Field(default="", max_length=40)


class SessionOut(Out):
    id: uuid.UUID
    created_at: datetime
    last_seen_at: datetime
    user_agent: str
    mfa: bool
    current: bool = False


# ------------------------------------------------------------------ people


class UserOut(Out):
    id: uuid.UUID
    login_id: str
    email: str | None
    display_name: str
    roles: list[str]
    status: str
    is_minor: bool
    language: str
    work_role: str | None
    department: str | None
    location: str | None
    hired_on: date | None
    row_version: int
    review_languages: list[str] = []


class UserPage(Out):
    items: list[UserOut]
    total: int


class UserNew(In):
    login_id: Login
    display_name: Text
    roles: Roles
    email: Email | None = None
    language: str = Field(default="en", max_length=8)
    is_minor: bool = False
    work_role: Text | None = None
    department: Text | None = None
    location: Text | None = None
    hired_on: date | None = None
    review_languages: Languages | None = None


class UserCreated(Out):
    user: UserOut
    #: Shown once, and only for people without an email address.
    one_time_code: str | None = None


class Change(In):
    row_version: int

    def changes(self) -> dict[str, Any]:
        """Fields the caller sent. Leaving a field out is not the same as clearing it."""
        return self.model_dump(exclude_unset=True, exclude={"row_version"})


class UserChange(Change):
    is_minor: bool = False
    display_name: Text = ""
    email: Email | None = None
    language: str = Field(default="", max_length=8)
    work_role: Text | None = None
    department: Text | None = None
    location: Text | None = None
    hired_on: date | None = None
    roles: Roles = []
    review_languages: Languages = []
    status: Literal["active", "suspended", "deactivated"] = "active"


class Reset(In):
    clear_mfa: bool = False


class CodeOut(Out):
    one_time_code: str | None = None


# ------------------------------------------------------------------ organisations


class OrgChange(Change):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)] = (
        ""
    )
    timezone: str = Field(default="", max_length=64)
    default_language: str = Field(default="", max_length=8)
    brand_colour: str = Field(default="", max_length=7)
    mfa_roles: Roles = []
    single_session: bool = False
    active: bool = True


class OrgNew(In):
    id: OrgCode
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    region: str = Field(default="ap-south-1", max_length=32)


class OrgListItem(Out):
    id: str
    name: str
    region: str
    active: bool
    assigned: bool


class Entered(Out):
    id: str
    name: str


# ------------------------------------------------------------------ audit and uploads


class AuditOut(Out):
    seq: int
    at: datetime
    actor_name: str | None
    actor_ref: str | None
    action: str
    entity_type: str
    entity_id: str
    details: dict[str, Any]


class AuditPage(Out):
    items: list[AuditOut]
    next_before: int | None


class ChainOut(Out):
    ok: bool
    entries: int
    problem: str | None


class UploadNew(In):
    kind: str = Field(max_length=16)
    filename: str = Field(min_length=1, max_length=255)
    size: int
    sha256: str = Field(max_length=64)


class UploadOut(Out):
    id: uuid.UUID
    kind: str
    filename: str
    size: int
    status: str
    reason: str | None


class UploadStarted(Out):
    upload: UploadOut
    part_size: int
    urls: list[str]


class UploadFinish(In):
    etags: list[Annotated[str, Field(max_length=128)]] = Field(min_length=1, max_length=400)


class Ready(Out):
    ready: bool
    checks: dict[str, bool]


class Problem(Out):
    """The body of every error."""

    code: str
    message: str
    correlation_id: str
    fields: list[str] = []
