"""The copy of guides and text lessons on a phone (docs/ARCHITECTURE.md §10).

The service only says what may be kept and for how long. It never sends a guide for certain roles, a
language that is not approved, or an address that would let a phone fetch a file later.
"""

from __future__ import annotations

import uuid
from datetime import timedelta

from app.core import audit
from app.core.db import TenantSession
from app.core.errors import DomainError
from app.core.principal import Principal
from app.core.security import sha256_hex, utcnow
from app.models import GuideVersion
from app.repositories import knowledge as knowledge_repo
from app.repositories import offline as repo
from app.schemas import field as s
from app.schemas.contracts import Outcome
from app.services.knowledge import delivery, events, guides, people
from app.services.learn import learner

#: D-06. Lessons hold no safety steps of their own, so they get the longest.
HOURS = {"HIGH": 72, "MEDIUM": 7 * 24, "LOW": 14 * 24}
LESSON_HOURS = HOURS["LOW"]
#: Every copy is locked long before this, so nobody needs to be called about it any more.
FORGET_AFTER = timedelta(days=90)
#: Older than this is a wrong clock, not a long journey.
OLDEST_EVENT = 30 * 24 * 3600


def _stamp(version: GuideVersion, language: str, text_hash: str | None) -> str:
    return sha256_hex(f"{version.id}:{language}:{version.content_hash}:{text_hash}")[:32]


def plan(db: TenantSession, who: Principal, body: s.SyncIn) -> s.FieldPlan:
    """Everything this phone may hold now. Whatever it has besides that, it deletes."""
    now, language = utcnow(), people.check_language(body.language)
    repo.seen(db, who.session_id, who.user_id, language, now)
    repo.drop_others(db, who.session_id, body.held)
    keep, restricted, other = [], 0, 0
    for x in delivery.keepable(db, who, language):
        if x.restricted:
            restricted += 1
        elif x.title is None:
            other += 1
        else:
            keep.append(
                s.KeepGuide(
                    key=x.key,
                    version_id=x.version.id,
                    stamp=_stamp(x.version, language, x.text_hash),
                    title=x.title,
                    risk=x.version.risk,
                    hours=HOURS[x.version.risk],
                )
            )
    lessons = [
        s.KeepLesson(
            course_id=version.course_id,
            step_id=step.id,
            course=version.title,
            title=step.title,
            language=version.language,
            done=done,
            hours=LESSON_HOURS,
        )
        for version, step, done in learner.readable_lessons(db, who)
    ]
    return s.FieldPlan(
        server_time=now,
        language=language,
        guides=sorted(keep, key=lambda g: g.title.casefold()),
        lessons=lessons,
        restricted=restricted,
        other_language=other,
    )


def texts(db: TenantSession, who: Principal, body: s.GuidesIn) -> list[s.KeptGuide]:
    """A guide that stopped being allowed since the plan is left out; the next sync drops it."""
    wanted, out = set(body.keys), []
    for x in delivery.keepable(db, who, people.check_language(body.language)):
        if x.key not in wanted or x.restricted or x.title is None:
            continue
        reply = delivery.answer(db, x.version, body.language, str(uuid.uuid4()))
        if reply.outcome is Outcome.ANSWER:
            # The addresses of recordings stop working in minutes.
            reply = reply.model_copy(update={"media_refs": []})
            stamp = _stamp(x.version, body.language, x.text_hash)
            out.append(s.KeptGuide(key=x.key, version_id=x.version.id, stamp=stamp, answer=reply))
    if out and repo.phone(db, who.session_id):
        repo.hold(db, who.session_id, [g.version_id for g in out])
    return out


def lessons(db: TenantSession, who: Principal, body: s.LessonsIn) -> list[s.KeptLesson]:
    wanted = {(x.course_id, x.step_id) for x in body.steps}
    return [
        s.KeptLesson(course_id=version.course_id, step_id=step.id, parts=learner.words_only(step))
        for version, step, _ in learner.readable_lessons(db, who)
        if (version.course_id, step.id) in wanted
    ]


def finish(db: TenantSession, who: Principal, body: s.FinishIn) -> s.FinishOut:
    """What happened offline, counted once, and what the phone holds after this sync."""
    now, refused = utcnow(), []
    me = delivery.reader(db, who)
    for e in body.events:
        at = now - timedelta(seconds=min(e.seconds_ago, OLDEST_EVENT))
        if e.kind == "guide" and e.version_id and e.language:
            version = knowledge_repo.one(db, GuideVersion, e.version_id)
            if version:
                events.opened_offline(db, me, e.id, version, e.language, at)
        elif e.course_id and e.step_id:
            try:
                learner.confirm(db, who, e.course_id, e.step_id, lesson_only=True)
            except DomainError:
                refused.append(e.id)
    repo.drop_others(db, who.session_id, body.held)
    return s.FinishOut(refused=refused)


def known(db: TenantSession, who: Principal) -> s.CopyOut:
    phone = repo.phone(db, who.session_id)
    return s.CopyOut(synced_at=phone.synced_at if phone else None)


def remove(db: TenantSession, who: Principal) -> None:
    repo.forget(db, who.session_id)


def forget_session(db: TenantSession, session_id: uuid.UUID) -> None:
    repo.forget(db, session_id)


def forget_old(db: TenantSession) -> None:
    repo.forget_before(db, utcnow() - FORGET_AFTER)


def reach(db: TenantSession, who: Principal, version_id: uuid.UUID) -> s.ReachOut:
    """Whom to contact when an approved guide was wrong. Looking is recorded."""
    version = guides.get_version(db, version_id)
    read = repo.readers(db, version.guide_id, version.number)
    refs = {r for r, _, _ in read if delivery.is_person(r)}
    names = people.names(db, refs)
    phones = repo.holders(db, version.id)
    audit.record(
        db,
        "guide.readers_listed",
        entity_type="guide_version",
        entity_id=str(version.id),
        actor_ref=who.actor_ref,
        readers=len(read),
        phones=len(phones),
    )
    return s.ReachOut(
        readers=[s.ReaderOut(name=names.get(r), last_at=at, times=n) for r, at, n in read],
        phones=[s.PhoneOut(name=n, synced_at=at) for n, at in phones],
    )
