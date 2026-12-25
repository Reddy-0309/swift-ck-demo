from __future__ import annotations

import enum
import uuid
from datetime import date, datetime

from sqlalchemy import (
    CheckConstraint,
    ForeignKeyConstraint,
    Index,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

from app.core.capabilities import ALLOWED_ROLES
from app.models.base import Base, IdMixin, TenantMixin, TimeMixin, VersionMixin


class OrgKind(enum.StrEnum):
    SWIFT = "swift"
    CLIENT = "client"


class UserStatus(enum.StrEnum):
    INVITED = "invited"
    ACTIVE = "active"
    SUSPENDED = "suspended"
    DEACTIVATED = "deactivated"
    #: The row stays so that results stay counted. Nothing in it tells who it was.
    ERASED = "erased"


def _one_of(column: str, values: type[enum.StrEnum]) -> str:
    return f"{column} IN ({', '.join(repr(v.value) for v in values)})"


def _user_fk() -> ForeignKeyConstraint:
    return ForeignKeyConstraint(
        ["tenant_id", "user_id"], ["core.users.tenant_id", "core.users.id"], ondelete="CASCADE"
    )


class Organisation(TimeMixin, VersionMixin, Base):
    """The tenant itself. ``id`` is the short code people type when they sign in."""

    __tablename__ = "organisations"
    __table_args__ = (
        CheckConstraint(_one_of("kind", OrgKind), name="kind"),
        CheckConstraint("id ~ '^[a-z0-9][a-z0-9-]{1,62}$'", name="id_format"),
        CheckConstraint("(kind = 'swift') = (id = 'swift')", name="one_swift"),
    )

    id: Mapped[str] = mapped_column(String(63), primary_key=True)
    kind: Mapped[str] = mapped_column(String(16))
    name: Mapped[str] = mapped_column(String(200))
    region: Mapped[str] = mapped_column(String(32))
    timezone: Mapped[str] = mapped_column(String(64), default="Asia/Kolkata")
    default_language: Mapped[str] = mapped_column(String(8), default="en")
    active: Mapped[bool] = mapped_column(default=True)
    brand_colour: Mapped[str] = mapped_column(String(7), default="#1F4E79")
    mfa_roles: Mapped[list[str]] = mapped_column(ARRAY(String(32)), default=list)
    single_session: Mapped[bool] = mapped_column(default=False)
    synthetic: Mapped[bool] = mapped_column(default=False)

    @property
    def available_roles(self) -> list[str]:
        return sorted(ALLOWED_ROLES[self.kind])


class User(IdMixin, TenantMixin, TimeMixin, VersionMixin, Base):
    __tablename__ = "users"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        UniqueConstraint("tenant_id", "actor_ref"),
        Index("uq_users_login", "tenant_id", text("lower(login_id)"), unique=True),
        CheckConstraint(_one_of("status", UserStatus), name="status"),
        CheckConstraint("origin IN ('console', 'sso', 'scim', 'lti')", name="origin"),
        # Nobody under 18 can be active without the consent of a parent or guardian.
        CheckConstraint(
            "NOT (is_minor AND status = 'active' AND consent_id IS NULL)", name="minor_has_consent"
        ),
        ForeignKeyConstraint(
            ["tenant_id", "consent_id"],
            ["core.consents.tenant_id", "core.consents.id"],
            name="fk_users_consent",
            use_alter=True,
        ),
        CheckConstraint(
            "status <> 'erased' OR (email IS NULL AND password_hash IS NULL AND display_name = '')",
            name="erased_is_empty",
        ),
        CheckConstraint(
            "status <> 'active' OR password_hash IS NOT NULL OR origin <> 'console'",
            name="active_has_password",
        ),
    )

    actor_ref: Mapped[uuid.UUID] = mapped_column(default=uuid.uuid4)
    login_id: Mapped[str] = mapped_column(String(120))
    email: Mapped[str | None] = mapped_column(String(254))
    display_name: Mapped[str] = mapped_column(String(120))
    password_hash: Mapped[str | None] = mapped_column(String(255))
    #: Where the account came from. People from other systems may have no password here.
    origin: Mapped[str] = mapped_column(String(8), default="console", server_default="console")
    roles: Mapped[list[str]] = mapped_column(ARRAY(String(32)), default=list)
    status: Mapped[str] = mapped_column(String(16), default=UserStatus.INVITED.value)
    is_minor: Mapped[bool] = mapped_column(default=False)
    language: Mapped[str] = mapped_column(String(8), default="en")
    work_role: Mapped[str | None] = mapped_column(String(64))
    department: Mapped[str | None] = mapped_column(String(120))
    location: Mapped[str | None] = mapped_column(String(120))
    hired_on: Mapped[date | None]
    #: The open consent of a parent or guardian.
    consent_id: Mapped[uuid.UUID | None]
    #: Since when the account is closed. The retention period counts from here.
    closed_at: Mapped[datetime | None]
    #: From then on this person cannot sign in without an authenticator (decision D-19).
    mfa_due_at: Mapped[datetime | None]


class UserLanguage(TenantMixin, Base):
    """Languages a person is qualified to review (PRD §5)."""

    __tablename__ = "user_languages"
    __table_args__ = (_user_fk(),)

    user_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    language: Mapped[str] = mapped_column(String(8), primary_key=True)


class UserSession(IdMixin, TenantMixin, Base):
    __tablename__ = "user_sessions"
    __table_args__ = (_user_fk(), Index("ix_user_sessions_user", "tenant_id", "user_id"))

    user_id: Mapped[uuid.UUID]
    refresh_hash: Mapped[str] = mapped_column(String(64))
    previous_hash: Mapped[str | None] = mapped_column(String(64))
    #: Somebody has used what the last refresh handed out, so its answer was not lost on the way.
    delivered: Mapped[bool] = mapped_column(server_default="true", default=False)
    rotated_at: Mapped[datetime]
    created_at: Mapped[datetime]
    last_seen_at: Mapped[datetime]
    expires_at: Mapped[datetime]
    revoked_at: Mapped[datetime | None]
    authenticated_at: Mapped[datetime]
    mfa: Mapped[bool] = mapped_column(default=False)
    user_agent: Mapped[str] = mapped_column(String(300), default="")
    #: The client organisation a Swift person has entered, or None when working at home.
    active_org: Mapped[str | None] = mapped_column(String(63))


class OneTimeCode(IdMixin, TenantMixin, Base):
    __tablename__ = "one_time_codes"
    __table_args__ = (_user_fk(), Index("ix_one_time_codes_user", "tenant_id", "user_id"))

    user_id: Mapped[uuid.UUID]
    purpose: Mapped[str] = mapped_column(String(16))
    code_hash: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime]
    expires_at: Mapped[datetime]
    used_at: Mapped[datetime | None]


class TotpDevice(TenantMixin, Base):
    __tablename__ = "totp_devices"
    __table_args__ = (_user_fk(),)

    user_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    sealed_secret: Mapped[str]
    confirmed_at: Mapped[datetime | None]
    last_step: Mapped[int] = mapped_column(default=0)


class RecoveryCode(IdMixin, TenantMixin, Base):
    __tablename__ = "recovery_codes"
    __table_args__ = (_user_fk(), Index("ix_recovery_codes_user", "tenant_id", "user_id"))

    user_id: Mapped[uuid.UUID]
    code_hash: Mapped[str] = mapped_column(String(64))
    used_at: Mapped[datetime | None]


class StaffAssignment(TenantMixin, Base):
    """Which clients a Swift person may enter. Rows live in the ``swift`` tenant."""

    __tablename__ = "staff_assignments"
    __table_args__ = (
        _user_fk(),
        CheckConstraint("client_id <> tenant_id", name="not_self"),
        CheckConstraint("tenant_id = 'swift'", name="swift_only"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    client_id: Mapped[str] = mapped_column(String(63), primary_key=True)
    created_at: Mapped[datetime]
