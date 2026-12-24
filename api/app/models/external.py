"""Accounts and people that come from a client's own systems."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import CheckConstraint, Index, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, Keyed, TenantMixin, TimeMixin, VersionMixin
from app.models.knowledge import REF, _in, _to

EXTERNAL = ("sso", "lti")
PURPOSES = ("sign_in", "link", "confirm")


class SsoConnection(TenantMixin, TimeMixin, VersionMixin, Base):
    """The organisation's identity provider. One each."""

    __tablename__ = "sso_connections"

    tenant_id: Mapped[str] = mapped_column(primary_key=True)
    issuer: Mapped[str] = mapped_column(String(500))
    client_id: Mapped[str] = mapped_column(String(200))
    sealed_secret: Mapped[str | None]
    domains: Mapped[list[str]] = mapped_column(ARRAY(String(253)), default=list)
    create_accounts: Mapped[bool] = mapped_column(default=False)
    enabled: Mapped[bool] = mapped_column(default=False)


class ExternalIdentity(Keyed, Base):
    """Who a person is to the other system. Never matched by email."""

    __tablename__ = "external_identities"
    __table_args__ = (
        UniqueConstraint("tenant_id", "kind", "issuer", "subject"),
        _to("users", "user_id", ondelete="CASCADE"),
        CheckConstraint(_in("kind", EXTERNAL), name="kind"),
        Index("ix_external_identities_user", "tenant_id", "user_id"),
    )

    user_id: Mapped[uuid.UUID]
    kind: Mapped[str] = mapped_column(String(8))
    issuer: Mapped[str] = mapped_column(String(500))
    subject: Mapped[str] = mapped_column(String(255))
    created_at: Mapped[datetime]


class SignInAttempt(Keyed, Base):
    """One trip to the other system and back. Works once, in the browser that began it."""

    __tablename__ = "sign_in_attempts"
    __table_args__ = (
        _to("users", "user_id", ondelete="CASCADE"),
        CheckConstraint(_in("kind", EXTERNAL), name="kind"),
        CheckConstraint(_in("purpose", PURPOSES), name="purpose"),
        Index("ix_sign_in_attempts_expires", "tenant_id", "expires_at"),
    )

    kind: Mapped[str] = mapped_column(String(8))
    purpose: Mapped[str] = mapped_column(String(16), default="sign_in")
    #: The address that the browser uses, and returns to.
    origin: Mapped[str] = mapped_column(String(300))
    state_hash: Mapped[str] = mapped_column(String(64))
    browser_hash: Mapped[str] = mapped_column(String(64))
    nonce: Mapped[str] = mapped_column(String(64))
    sealed_verifier: Mapped[str | None]
    user_id: Mapped[uuid.UUID | None]
    session_id: Mapped[uuid.UUID | None]
    created_at: Mapped[datetime]
    expires_at: Mapped[datetime]
    returned_at: Mapped[datetime | None]
    verified_at: Mapped[datetime | None]
    used_at: Mapped[datetime | None]
    #: What an LTI launch asked for.
    detail: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    #: When the person last proved to the other system who they are, if it said.
    proved_at: Mapped[datetime | None]


class ScimToken(Keyed, Base):
    """Lets the client's directory create and end accounts. Shown once, stored hashed."""

    __tablename__ = "scim_tokens"
    __table_args__ = (
        Index(
            "uq_scim_tokens_live", "tenant_id", unique=True, postgresql_where="revoked_at IS NULL"
        ),
    )

    token_hash: Mapped[str] = mapped_column(String(64))
    created_by_ref: Mapped[str] = mapped_column(REF)
    created_at: Mapped[datetime]
    last_used_at: Mapped[datetime | None]
    revoked_at: Mapped[datetime | None]


class ScimUser(TenantMixin, Base):
    """What the directory calls a person here."""

    __tablename__ = "scim_users"
    __table_args__ = (
        _to("users", "user_id", ondelete="CASCADE"),
        Index("ix_scim_users_external", "tenant_id", "external_id"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    external_id: Mapped[str | None] = mapped_column(String(255))
    given_name: Mapped[str] = mapped_column(String(120), default="")
    family_name: Mapped[str] = mapped_column(String(120), default="")
    deleted_at: Mapped[datetime | None]


class ScimGroup(TenantMixin, Base):
    """Marks a group that the directory keeps. Staff see it but cannot change it."""

    __tablename__ = "scim_groups"
    __table_args__ = (_to("groups", "group_id", ondelete="CASCADE"),)

    group_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    external_id: Mapped[str | None] = mapped_column(String(255))
