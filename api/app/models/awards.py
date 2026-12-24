"""Certificates and skills."""

from __future__ import annotations

import uuid
from datetime import date, datetime

from sqlalchemy import CheckConstraint, Index, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, Keyed, TenantMixin, TimeMixin, VersionMixin
from app.models.knowledge import REF, _in, _to

REVOKED_FOR = ("error", "misconduct", "course_faulty")


class CertificateRule(TenantMixin, TimeMixin, Base):
    """What finishing a course earns. No row means no certificate."""

    __tablename__ = "certificate_rules"
    __table_args__ = (
        _to("courses", "course_id", ondelete="CASCADE"),
        CheckConstraint("months IS NULL OR months BETWEEN 1 AND 120", name="months"),
        CheckConstraint("renew_days BETWEEN 0 AND 365", name="renew_days"),
    )

    course_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    #: How long it is valid. Null means for ever.
    months: Mapped[int | None]
    #: The course opens again this many days before the end.
    renew_days: Mapped[int]


class Certificate(Keyed, Base):
    """What it says never changes. A database trigger keeps it that way."""

    __tablename__ = "certificates"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        UniqueConstraint("tenant_id", "number"),
        UniqueConstraint("tenant_id", "code"),
        UniqueConstraint("tenant_id", "enrolment_id"),
        _to("users", "user_id"),
        _to("courses", "course_id"),
        _to("enrolments", "enrolment_id"),
        CheckConstraint("(revoked_at IS NULL) = (revoked_for IS NULL)", name="revoked"),
        CheckConstraint(f"revoked_for IS NULL OR {_in('revoked_for', REVOKED_FOR)}", name="reason"),
        Index("ix_certificates_user", "tenant_id", "user_id"),
        Index("ix_certificates_expires", "tenant_id", "expires_on"),
    )

    number: Mapped[int]
    #: Printed on the certificate, so that anybody can check it.
    code: Mapped[str] = mapped_column(String(32))
    user_id: Mapped[uuid.UUID]
    course_id: Mapped[uuid.UUID]
    enrolment_id: Mapped[uuid.UUID]
    holder: Mapped[str] = mapped_column(String(120))
    title: Mapped[str] = mapped_column(String(200))
    language: Mapped[str] = mapped_column(String(8))
    issued_at: Mapped[datetime]
    #: The last day it is valid, where the organisation is.
    expires_on: Mapped[date | None]
    revoked_at: Mapped[datetime | None]
    revoked_for: Mapped[str | None] = mapped_column(String(32))
    revoked_by_ref: Mapped[str | None] = mapped_column(REF)


class Skill(Keyed, TimeMixin, VersionMixin, Base):
    __tablename__ = "skills"
    __table_args__ = (UniqueConstraint("tenant_id", "id"), UniqueConstraint("tenant_id", "name"))

    name: Mapped[str] = mapped_column(String(120))
    description: Mapped[str] = mapped_column(String(2000), default="")


class CourseSkill(TenantMixin, Base):
    """Finishing the course proves the skill at this level."""

    __tablename__ = "course_skills"
    __table_args__ = (
        _to("courses", "course_id", ondelete="CASCADE"),
        _to("skills", "skill_id", ondelete="CASCADE"),
        CheckConstraint("level BETWEEN 1 AND 3", name="level"),
    )

    course_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    skill_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    level: Mapped[int]


class RoleSkill(TenantMixin, Base):
    """The level that a kind of work needs."""

    __tablename__ = "role_skills"
    __table_args__ = (
        _to("skills", "skill_id", ondelete="CASCADE"),
        CheckConstraint("level BETWEEN 1 AND 3", name="level"),
    )

    skill_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    work_role: Mapped[str] = mapped_column(String(64), primary_key=True)
    level: Mapped[int]
