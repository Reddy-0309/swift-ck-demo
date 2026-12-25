"""Lessons learned, and one search over finished work, which never reaches other clients."""

from __future__ import annotations

import re
import unicodedata
import uuid

from app.core import audit
from app.core.capabilities import Cap
from app.core.config import SWIFT_TENANT
from app.core.db import TenantSession, tenant_scope
from app.core.errors import Conflict, Forbidden, NotFound
from app.core.principal import Principal
from app.core.security import utcnow
from app.models import Lesson, Project, SharedLesson
from app.repositories import identity, rows
from app.repositories import together as repo
from app.schemas import together as s
from app.schemas.knowledge import fields
from app.services import limits
from app.services.knowledge import people
from app.services.studio import projects

SHOWN = 50
#: Letters before and after the first word that was found.
AROUND = 100
_CHECKERS = frozenset({Cap.PROJECT_MANAGE, Cap.QA_SIGNOFF})


def _may_share(who: Principal, row: Lesson) -> bool:
    return row.shared_at is None and row.by_ref != who.actor_ref and bool(_CHECKERS & who.caps)


def listing(db: TenantSession, who: Principal, project_id: uuid.UUID) -> list[s.LessonOut]:
    projects.get(db, project_id)
    found = repo.lessons(db, project_id)
    names = people.names(db, {x.by_ref for x in found})
    return [
        s.LessonOut(
            **fields(s.LessonOut, x), by=names.get(x.by_ref), may_share=_may_share(who, x),
            may_change=x.shared_at is None and x.by_ref == who.actor_ref,
        )
        for x in found
    ]  # fmt: skip


def add(db: TenantSession, who: Principal, project_id: uuid.UUID, body: s.LessonIn) -> uuid.UUID:
    project = projects.get(db, project_id)
    row = Lesson(
        id=uuid.uuid4(), tenant_id=db.tenant_id, project_id=project.id, by_ref=who.actor_ref,
        **body.model_dump(),
    )  # fmt: skip
    db.add(row)
    return row.id


def _open(db: TenantSession, lesson_id: uuid.UUID, version: int) -> Lesson:
    row = rows.one(db, Lesson, lesson_id, lock=True)
    if row is None:
        raise NotFound("Lesson not found")
    projects.fresh(row, version)
    if row.shared_at:
        raise Conflict("The lesson is already in the collection", code="already_shared")
    return row


def _own(db: TenantSession, who: Principal, lesson_id: uuid.UUID, version: int) -> Lesson:
    row = _open(db, lesson_id, version)
    if row.by_ref != who.actor_ref:
        raise Forbidden("Only the writer changes a lesson", code="not_the_writer")
    return row


def change(db: TenantSession, who: Principal, lesson_id: uuid.UUID, body: s.LessonChange) -> None:
    row = _own(db, who, lesson_id, body.row_version)
    for k, v in body.model_dump(exclude={"row_version"}).items():
        setattr(row, k, v)


def drop(db: TenantSession, who: Principal, lesson_id: uuid.UUID, version: int) -> None:
    db.delete(_own(db, who, lesson_id, version))


def _plain(text: str) -> str:
    """Only letters, marks and digits, one space between words, so that a comma hides nothing."""
    norm = unicodedata.normalize("NFKC", text).casefold()
    kept = "".join(c if unicodedata.category(c)[0] in "LMN" else " " for c in norm)
    return f" {' '.join(kept.split())} "


def points_to_client(org: str, project: Project, code: str, text: str) -> bool:
    """The client's name or the first word of it, the project's title or its number."""
    plain, first = _plain(text), _plain(org).split()[:1]
    tells = [org, project.title, code, *(w for w in first if len(w) > 3)]
    return any(_plain(x) in plain for x in tells if _plain(x).strip())


def share(db: TenantSession, who: Principal, lesson_id: uuid.UUID, body: s.LessonShare) -> None:
    """A second person copies the words, and nothing else, into Swift's own organisation."""
    who.require(*_CHECKERS)
    row = _open(db, lesson_id, body.row_version)
    if row.by_ref == who.actor_ref:
        raise Forbidden("Somebody else has to check the lesson", code="own_work")
    project, org = projects.get(db, row.project_id), identity.organisation(db)
    assert org is not None
    code = projects.code(db.tenant_id, project.number)
    if points_to_client(org.name, project, code, f"{row.title}\n{row.happened}\n{row.advice}"):
        raise Conflict("The text points to the client", code="points_to_the_client")
    row.shared_at, row.shared_by_ref = utcnow(), who.actor_ref
    projects.note(db, who, project.id, "lesson_shared", lesson=row.title)
    projects.event(db, "lesson.shared", who, "lesson", row.id, project=project.number)
    with tenant_scope(db, SWIFT_TENANT):
        copy = SharedLesson(
            id=uuid.uuid4(), tenant_id=db.tenant_id, title=row.title, happened=row.happened,
            advice=row.advice, written_by_ref=row.by_ref, checked_by_ref=who.actor_ref,
            at=row.shared_at,
        )  # fmt: skip
        db.add(copy)
        projects.event(db, "lesson.collected", who, "shared_lesson", copy.id)


def withdraw(db: TenantSession, who: Principal, shared_id: uuid.UUID) -> None:
    who.require(*_CHECKERS)
    with tenant_scope(db, SWIFT_TENANT):
        row = rows.one(db, SharedLesson, shared_id, lock=True)
        if row is None or row.withdrawn_at:
            raise NotFound("Lesson not found")
        row.withdrawn_at, row.withdrawn_by_ref = utcnow(), who.actor_ref
        audit.record(
            db, "lesson.withdrawn", entity_type="shared_lesson", entity_id=str(row.id),
            actor_ref=who.actor_ref,
        )  # fmt: skip


# ---------------------------------------------------------------------------- past work


def _snippet(text: str, words: list[str]) -> str:
    """The part around the first word that was found."""
    flat = re.sub(r"\s+", " ", text).strip()
    places = [m.start() for w in words if (m := re.search(re.escape(w), flat, re.IGNORECASE))]
    begin = max(min(places, default=0) - AROUND, 0)
    end = begin + 2 * AROUND
    return ("…" if begin else "") + flat[begin:end].strip() + ("…" if end < len(flat) else "")


def search(db: TenantSession, who: Principal, text: str) -> s.PastWork:
    limits.hit(limits.PAST_WORK, str(who.user_id))
    words = unicodedata.normalize("NFC", text).split()[:10]
    found = repo.past_work(db, words, SHOWN + 1)
    with tenant_scope(db, SWIFT_TENANT):
        found += repo.collection(db, words, SHOWN + 1)
    found.sort(key=lambda h: h.at, reverse=True)
    return s.PastWork(
        more=len(found) > SHOWN, may_withdraw=bool(_CHECKERS & who.caps),
        hits=[
            s.PastWorkHit.model_validate(
                {**fields(s.PastWorkHit, h), "snippet": _snippet(h.text, words)}
            )
            for h in found[:SHOWN]
        ],
    )  # fmt: skip
