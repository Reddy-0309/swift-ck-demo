from __future__ import annotations

import uuid
from datetime import date
from typing import Annotated, Literal

from pydantic import Field, StringConstraints

from app.schemas.identity import In, Out
from app.schemas.learn import Name, Words

Level = Annotated[int, Field(ge=1, le=3)]
CertificateState = Literal["valid", "lapsed", "revoked"]


class CertificateRuleIn(In):
    months: int | None = Field(default=None, ge=1, le=120)
    renew_days: int = Field(default=30, ge=0, le=365)


class SkillLevel(In):
    skill_id: uuid.UUID
    level: Level


class Outcomes(In):
    """What finishing the course earns."""

    certificate: CertificateRuleIn | None
    skills: Annotated[list[SkillLevel], Field(max_length=100)] = Field(default=[])


class CertificateOut(Out):
    id: uuid.UUID
    label: str
    course_id: uuid.UUID
    title: str
    language: str
    holder: str
    organisation: str
    brand_colour: str
    state: CertificateState
    #: On the client's calendar, so that paper and public page say the same everywhere.
    issued_on: date
    expires_on: date | None
    verify_url: str


class CertificateRow(Out):
    id: uuid.UUID
    label: str
    holder: str
    login_id: str
    title: str
    state: CertificateState
    issued_on: date
    expires_on: date | None
    revoked_for: str | None


class CertificatePage(Out):
    items: list[CertificateRow]
    total: int


class Revoke(In):
    reason: Literal["error", "misconduct", "course_faulty"]


class Verified(Out):
    """All that a stranger with the code learns."""

    label: str
    state: CertificateState
    #: First name and initials: enough to compare with the paper, too little to look somebody up.
    holder: str
    title: str
    language: str
    organisation: str
    issued_on: date
    expires_on: date | None


class RoleNeed(In):
    work_role: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]
    level: Level


class SkillIn(In):
    name: Name
    description: Words = ""
    needs: Annotated[list[RoleNeed], Field(max_length=200)] = Field(default=[])
    row_version: int = Field(default=0, ge=0)


class SkillOut(Out):
    id: uuid.UUID
    name: str
    description: str
    needs: list[RoleNeed]
    row_version: int


class SkillCell(Out):
    skill_id: uuid.UUID
    needed: int
    held: int
    lapses_on: date | None
    #: Held before, and not any more.
    lapsed: bool


class SkillRow(Out):
    user_id: uuid.UUID
    name: str
    work_role: str | None
    cells: list[SkillCell]


class SkillMatrix(Out):
    skills: list[SkillOut]
    rows: list[SkillRow]
    more: bool


class MySkill(Out):
    name: str
    description: str
    needed: int
    held: int
    lapses_on: date | None
    lapsed: bool
