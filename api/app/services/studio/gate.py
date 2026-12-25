"""What a deliverable needs before it may go on, and before its content may be published.

Kept small and free of other services, because publishing courses and guides calls it.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field

from app.core.db import TenantSession
from app.core.errors import Conflict
from app.models import Build, Deliverable, ProjectStage, ProjectTask, SignOff
from app.repositories import quality
from app.repositories import studio as store


@dataclass
class Facts:
    """Everything about the deliverables of a project that decides whether they may move."""

    stages: list[ProjectStage]
    tasks: dict[uuid.UUID, list[ProjectTask]] = field(default_factory=dict)
    #: Newest first.
    builds: dict[uuid.UUID, list[Build]] = field(default_factory=dict)
    sign_offs: dict[uuid.UUID, list[SignOff]] = field(default_factory=dict)
    open_pins: dict[uuid.UUID, int] = field(default_factory=dict)
    #: Critical and major ones that are not closed, also those that wait for their retest.
    serious: dict[uuid.UUID, int] = field(default_factory=dict)

    def decision(self, build: Build, kind: str) -> SignOff | None:
        """The last word counts."""
        return next((s for s in self.sign_offs.get(build.id, []) if s.kind == kind), None)

    def approved(self, build: Build | None, kind: str) -> bool:
        found = self.decision(build, kind) if build else None
        return found is not None and found.decision == "approved"

    def newest(self, deliverable: Deliverable, stage: ProjectStage | None = None) -> Build | None:
        """A build that is still being prepared counts: what was signed is no longer the last."""
        return next(
            (
                b
                for b in self.builds.get(deliverable.id, [])
                if b.status != "failed" and (stage is None or b.stage_id == stage.id)
            ),
            None,
        )

    def rounds(self, deliverable: Deliverable, stage: ProjectStage) -> int:
        return sum(
            b.stage_id == stage.id and b.shared_at is not None
            for b in self.builds.get(deliverable.id, [])
        )


def facts(db: TenantSession, stages: Sequence[ProjectStage], items: Iterable[Deliverable]) -> Facts:
    ids = [d.id for d in items]
    out = Facts(list(stages), open_pins=store.open_pins(db, ids), serious=quality.serious(db, ids))
    for t in store.tasks(db, ids):
        out.tasks.setdefault(t.deliverable_id, []).append(t)
    builds = store.builds(db, ids)
    for b in builds:
        out.builds.setdefault(b.deliverable_id, []).append(b)
    for s in store.sign_offs(db, [b.id for b in builds]):
        out.sign_offs.setdefault(s.build_id, []).append(s)
    return out


def blockers(known: Facts, item: Deliverable) -> list[str]:
    """What stops it from leaving its stage. Every gate behind it is looked at again, so moving
    the stages around does not let anything skip one."""
    here = next(s.position for s in known.stages if s.id == item.stage_id)
    passed = [s for s in known.stages if s.position <= here]
    ids = {s.id for s in passed}
    out = []
    if any(
        t.required and not t.done_at and t.stage_id in ids for t in known.tasks.get(item.id, [])
    ):
        out.append("tasks_open")
    if known.open_pins.get(item.id):
        out.append("comments_open")
    if any(
        s.gate == "client" and not known.approved(known.newest(item, s), "client") for s in passed
    ):
        out.append("client_signoff_missing")
    if any(s.gate == "release" for s in passed) and not known.approved(
        known.newest(item), "release"
    ):
        out.append("release_signoff_missing")
    # Also one that was found after the sign-off.
    if any(s.gate == "release" for s in passed) and known.serious.get(item.id):
        out.append("defects_open")
    return out


def check_publish(
    db: TenantSession,
    fingerprint: str,
    *,
    course_id: uuid.UUID | None = None,
    guide_id: uuid.UUID | None = None,
) -> None:
    """Content of an open project is published only as QA signed it off, to the letter."""
    for item in store.linked(db, course_id=course_id, guide_id=guide_id):
        known = facts(db, [], [item])
        newest = known.newest(item)
        if newest is None or newest.sha256 != fingerprint or not known.approved(newest, "release"):
            raise Conflict(
                "This belongs to a project. Make a build of it as it is now, and let QA sign it"
                " off before you publish it.",
                code="release_signoff_missing",
            )
        if known.serious.get(item.id):
            raise Conflict("A critical or major defect is not closed yet", code="defects_open")
