"""Practice: scenarios whose every rule cites approved guidance."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    Index,
    PrimaryKeyConstraint,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, Keyed, TenantMixin, TimeMixin, VersionMixin
from app.models.knowledge import REF, _in, _to

SCENARIO_STATES = ("draft", "in_review", "published", "superseded", "withdrawn")
MODES = ("assisted", "independent")


class Scenario(Keyed, TimeMixin, Base):
    __tablename__ = "scenarios"
    __table_args__ = (UniqueConstraint("tenant_id", "id"), UniqueConstraint("tenant_id", "code"))

    code: Mapped[str] = mapped_column(String(64))
    created_by_ref: Mapped[str] = mapped_column(REF)


class ScenarioVersion(Keyed, TimeMixin, VersionMixin, Base):
    __tablename__ = "scenario_versions"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        UniqueConstraint("tenant_id", "scenario_id", "number"),
        _to("scenarios", "scenario_id"),
        CheckConstraint(_in("state", SCENARIO_STATES), name="state"),
        CheckConstraint("cardinality(editor_refs) > 0", name="has_author"),
        CheckConstraint(
            "state NOT IN ('published', 'superseded', 'withdrawn')"
            " OR (approved_by_ref IS NOT NULL AND published_at IS NOT NULL)",
            name="published_is_approved",
        ),
        CheckConstraint(
            "approved_by_ref IS NULL OR NOT approved_by_ref = ANY (editor_refs)", name="four_eyes"
        ),
        Index(
            "uq_scenario_versions_open",
            "tenant_id",
            "scenario_id",
            unique=True,
            postgresql_where=text("state IN ('draft', 'in_review')"),
        ),
        Index(
            "uq_scenario_versions_live",
            "tenant_id",
            "scenario_id",
            unique=True,
            postgresql_where=text("state = 'published'"),
        ),
    )

    scenario_id: Mapped[uuid.UUID]
    number: Mapped[int]
    state: Mapped[str] = mapped_column(String(16))
    title: Mapped[str] = mapped_column(String(200))
    language: Mapped[str] = mapped_column(String(8))
    #: Situation, rules, scenes and choices, as ``schemas.practice.ScenarioBody``.
    body: Mapped[dict[str, Any]] = mapped_column(JSONB)
    #: Rule key to the hash of the cited words as they were when this was approved.
    cited: Mapped[dict[str, str]] = mapped_column(JSONB, default=dict)
    editor_refs: Mapped[list[str]] = mapped_column(ARRAY(REF))
    #: What the reviewer said when it went back.
    note: Mapped[str] = mapped_column(Text, default="")
    approved_by_ref: Mapped[str | None] = mapped_column(REF)
    published_at: Mapped[datetime | None]


class ScenarioGuide(TenantMixin, Base):
    """Which guides a version cites, so that a withdrawal finds its scenarios."""

    __tablename__ = "scenario_guides"
    __table_args__ = (
        PrimaryKeyConstraint("version_id", "guide_id"),
        _to("scenario_versions", "version_id", ondelete="CASCADE"),
        _to("guides", "guide_id"),
        Index("ix_scenario_guides_guide", "tenant_id", "guide_id"),
    )

    version_id: Mapped[uuid.UUID]
    guide_id: Mapped[uuid.UUID]


class ScenarioAttempt(Keyed, VersionMixin, Base):
    __tablename__ = "scenario_attempts"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        _to("scenario_versions", "version_id"),
        _to("users", "user_id"),
        CheckConstraint(_in("mode", MODES), name="mode"),
        CheckConstraint(_in("state", ("open", "finished", "ended")), name="state"),
        CheckConstraint(
            "(state = 'finished') = (score IS NOT NULL AND passed IS NOT NULL)", name="scored"
        ),
        CheckConstraint("score BETWEEN 0 AND 100", name="percent"),
        CheckConstraint("mode = 'assisted' OR hints = 0", name="independent_has_no_hints"),
        Index(
            "uq_scenario_attempts_open",
            "tenant_id",
            "user_id",
            "version_id",
            "mode",
            unique=True,
            postgresql_where=text("state = 'open'"),
        ),
        Index("ix_scenario_attempts_user", "tenant_id", "user_id", "started_at"),
        Index("ix_scenario_attempts_version", "tenant_id", "version_id"),
    )

    version_id: Mapped[uuid.UUID]
    user_id: Mapped[uuid.UUID]
    mode: Mapped[str] = mapped_column(String(16))
    state: Mapped[str] = mapped_column(String(16))
    #: The keys of the choices, in order.
    choices: Mapped[list[str]] = mapped_column(ARRAY(String(32)))
    hints: Mapped[int] = mapped_column(default=0)
    #: Whether the hint of the present scene was asked for.
    hinted: Mapped[bool] = mapped_column(default=False)
    score: Mapped[int | None]
    passed: Mapped[bool | None]
    #: For each rule: met, broken or missed, and the choice that decided it.
    results: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    started_at: Mapped[datetime]
    finished_at: Mapped[datetime | None]
