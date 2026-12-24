"""Optional extras. Off until the organisation turns them on, and never there for under-18s."""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from datetime import date, timedelta
from typing import Any

from app.core import audit
from app.core.capabilities import Cap
from app.core.config import get_settings
from app.core.db import TenantSession
from app.core.errors import Conflict, Forbidden, Invalid, NotFound
from app.core.principal import Principal
from app.core.security import utcnow
from app.models import (
    CourseQuestion,
    EngagementSettings,
    Enrolment,
    FeedCard,
    Group,
    LeaderboardMember,
)
from app.repositories import engagement as store
from app.repositories import identity, rows
from app.repositories import learn as repo
from app.schemas import engagement as e
from app.services import limits, users
from app.services.knowledge import delivery
from app.services.learn import certificates, questions
from app.services.privacy import consent

SWITCHES = ("rewards", "leaderboard", "feed", "questions")
POINTS = {"step": 10, "course": 50, "card": 5}
LEADERBOARD_DAYS = 30


def _event(
    db: TenantSession, action: str, who: Principal, kind: str, id_: object, **d: Any
) -> None:
    audit.record(
        db, action, entity_type=kind, entity_id=str(id_), actor_ref=who.actor_ref, **d
    )  # fmt: skip


def _today(db: TenantSession) -> date:
    org = identity.organisation(db)
    assert org is not None
    return certificates.local_day(org)


# ---------------------------------------------------------------------------- switches


def extras(db: TenantSession) -> e.ExtrasOut:
    row = store.settings(db)
    if row is None:
        return e.ExtrasOut(**dict.fromkeys(SWITCHES, False), row_version=0)
    return e.ExtrasOut.model_validate(row)


def set_extras(db: TenantSession, who: Principal, body: e.Extras) -> None:
    row = store.settings(db, lock=True)
    if (row.row_version if row else 0) != body.row_version:
        raise Conflict("Someone else changed this. Reload and try again.", code="stale")
    if row is None:
        row = EngagementSettings(tenant_id=db.tenant_id)
        db.add(row)
    for name in SWITCHES:
        setattr(row, name, getattr(body, name))
    _event(
        db, "engagement.changed", who, "organisation", db.tenant_id,
        on=[n for n in SWITCHES if getattr(body, n)],
    )  # fmt: skip
    db.flush()


def _may(db: TenantSession, user_id: uuid.UUID, switch: str) -> bool:
    row = store.settings(db)
    if row is None or not getattr(row, switch):
        return False
    person = identity.user(db, user_id)
    return person is not None and not person.is_minor


def _need(db: TenantSession, who: Principal, switch: str) -> None:
    if not _may(db, who.user_id, switch):
        raise NotFound("This is not turned on here", code="not_turned_on")


# ---------------------------------------------------------------------------- points


def reward(db: TenantSession, user_id: uuid.UUID, kind: str, ref: uuid.UUID) -> None:
    if _may(db, user_id, "rewards"):
        store.add_points(db, user_id, kind, ref, POINTS[kind], _today(db))


def step_done(db: TenantSession, enrolment: Enrolment, step_key: uuid.UUID) -> None:
    reward(db, enrolment.user_id, "step", uuid.uuid5(enrolment.id, str(step_key)))


def course_done(db: TenantSession, enrolment: Enrolment) -> None:
    reward(db, enrolment.user_id, "course", enrolment.id)


def in_a_row(days: set[date], today: date) -> int:
    """Until midnight tonight, yesterday's run still counts."""
    day = today if today in days else today - timedelta(days=1)
    n = 0
    while day - timedelta(days=n) in days:
        n += 1
    return n


def longest(days: Iterable[date]) -> int:
    best = run = 0
    last: date | None = None
    for day in sorted(days):
        run = run + 1 if last and day - last == timedelta(days=1) else 1
        best, last = max(best, run), day
    return best


def badges(courses: int, run: int, points: int) -> list[e.Badge]:
    earned: list[tuple[e.Badge, bool]] = [
        ("course_1", courses >= 1),
        ("course_5", courses >= 5),
        ("course_10", courses >= 10),
        ("days_7", run >= 7),
        ("days_30", run >= 30),
        ("points_500", points >= 500),
    ]
    return [name for name, has in earned if has]


def _teams(db: TenantSession, who: Principal) -> list[e.Team]:
    since = _today(db) - timedelta(days=LEADERBOARD_DAYS)
    out = []
    for group in rows.some(db, Group, repo.groups_of(db, who.user_id)).values():
        members = {m.user_id for m in repo.members(db, [group.id]) if not m.teaches}
        ranked = store.ranking(db, members, since)
        enough = len(ranked) >= get_settings().min_cell_size
        places = [1 + sum(p > points for _, _, p in ranked) for _, _, points in ranked]
        out.append(
            e.Team(
                name=group.name, enough=enough,
                ranks=[
                    e.Rank(name=name, points=points, place=place, me=user_id == who.user_id)
                    for (user_id, name, points), place in zip(ranked, places, strict=True)
                ]
                if enough else [],
            )
        )  # fmt: skip
    return sorted(out, key=lambda t: t.name.casefold())


def mine(db: TenantSession, who: Principal) -> e.MyExtras:
    on = {name: _may(db, who.user_id, name) for name in SWITCHES}
    on["leaderboard"] = on["leaderboard"] and on["rewards"]
    days = store.days(db, who.user_id) if on["rewards"] else set()
    points = store.total(db, who.user_id) if on["rewards"] else 0
    listed = on["leaderboard"] and store.is_member(db, who.user_id)
    return e.MyExtras(
        **on, points=points, days_in_a_row=in_a_row(days, _today(db)),
        badges=badges(store.courses_done(db, who.user_id), longest(days), points)
        if on["rewards"] else [],
        on_leaderboard=listed,
        # People who are not on the list do not get to look at it.
        teams=_teams(db, who) if listed else [],
    )  # fmt: skip


def join(db: TenantSession, who: Principal, on: bool) -> None:
    _need(db, who, "leaderboard")
    if on and not store.is_member(db, who.user_id):
        db.add(LeaderboardMember(tenant_id=db.tenant_id, user_id=who.user_id, joined_at=utcnow()))
        db.flush()
        consent.start(db, who, "leaderboard")
    if not on:
        store.leave(db, who.user_id)
        consent.end(db, who, users.get(db, who.user_id), "leaderboard")


# ---------------------------------------------------------------------------- short cards


def cards(db: TenantSession) -> list[e.CardOut]:
    seen = store.seen_counts(db)
    return [
        e.CardOut(
            id=c.id, title=c.title, text=c.text, language=c.language, guide_id=c.guide_id,
            question=questions.thaw(c.question) if c.question else None,
            state=c.state, seen=seen.get(c.id, (0, 0))[0], right=seen.get(c.id, (0, 0))[1],
            row_version=c.row_version,
        )
        for c in store.cards(db)
    ]  # fmt: skip


def _card(db: TenantSession, card_id: uuid.UUID, row_version: int) -> FeedCard:
    row = rows.one(db, FeedCard, card_id, lock=True)
    if row is None:
        raise NotFound("Card not found")
    if row.row_version != row_version:
        raise Conflict("Someone else changed this. Reload and try again.", code="stale")
    return row


def save_card(
    db: TenantSession, who: Principal, card_id: uuid.UUID | None, body: e.CardIn
) -> uuid.UUID:
    if body.guide_id and not delivery.live_guides(db, {body.guide_id}):
        raise Invalid("Choose a guide that is in effect", code="guide_not_live")
    if card_id is None:
        row = FeedCard(id=uuid.uuid4(), tenant_id=db.tenant_id, created_by_ref=who.actor_ref)
        db.add(row)
    else:
        row = _card(db, card_id, body.row_version)
        if row.state != "draft":
            raise Conflict("A published card cannot be changed", code="card_published")
    row.title, row.text, row.language = body.title, body.text, body.language
    row.guide_id = body.guide_id
    row.question = questions.freeze(body.question) if body.question else None
    db.flush()
    return row.id


def move_card(db: TenantSession, who: Principal, card_id: uuid.UUID, body: e.CardMove) -> None:
    row = _card(db, card_id, body.row_version)
    if row.state == "archived" or row.state == body.state:
        raise Conflict("This card has already moved on", code="card_published")
    row.state = body.state
    if body.state == "published":
        row.published_at = utcnow()
    _event(db, "card.moved", who, "card", row.id, state=row.state)


def feed(db: TenantSession, who: Principal, language: str) -> list[e.CardShown]:
    _need(db, who, "feed")
    keys = {g.guide_id: g.key for g in delivery.library(db, who, language)}
    return [
        e.CardShown(
            id=c.id, title=c.title, text=c.text, language=c.language,
            guide_key=keys.get(c.guide_id) if c.guide_id else None,
            question=questions.ask(c.question) if c.question else None,
        )
        for c in store.feed(db, who.user_id, language, 20)
        # A card about a guide that was withdrawn, or that is for other people, is not shown.
        if c.guide_id is None or c.guide_id in keys
    ]  # fmt: skip


def see_card(
    db: TenantSession, who: Principal, card_id: uuid.UUID, body: e.CardSeen
) -> e.CardResult:
    _need(db, who, "feed")
    row = rows.one(db, FeedCard, card_id)
    if row is None or row.state != "published":
        raise NotFound("Card not found")
    right = questions.is_right(row.question, body.answer) if row.question else None
    if store.note_seen(
        db, {"card_id": row.id, "user_id": who.user_id, "at": utcnow(), "right": right}
    ):
        reward(db, who.user_id, "card", row.id)
    if row.question is None:
        return e.CardResult(right=None, answer=None, explanation=None)
    told = questions.explain(row.question, bool(right))
    return e.CardResult(right=right, answer=told.answer, explanation=told.explanation)


# ---------------------------------------------------------------------------- questions


def _on_course(db: TenantSession, who: Principal, course_id: uuid.UUID) -> None:
    _need(db, who, "questions")
    row = repo.enrolment(db, who.user_id, course_id)
    if row is None or row.removed_at:
        raise NotFound("Course not found")


def ask(db: TenantSession, who: Principal, course_id: uuid.UUID, text: str) -> None:
    _on_course(db, who, course_id)
    limits.hit(limits.QUESTIONS, str(who.user_id))
    db.add(
        CourseQuestion(
            id=uuid.uuid4(), tenant_id=db.tenant_id, course_id=course_id, user_id=who.user_id,
            user_ref=who.actor_ref, text=text, asked_at=utcnow(),
        )
    )  # fmt: skip


def asked(db: TenantSession, who: Principal, course_id: uuid.UUID) -> list[e.AskedOut]:
    _on_course(db, who, course_id)
    return [
        e.AskedOut(
            id=q.id, text=q.text, answer=q.answer, state=q.state,
            mine=q.user_id == who.user_id,
        )
        for q in store.course_questions(db, course_id=course_id)
        if q.state == "shown" or q.user_id == who.user_id
    ]  # fmt: skip


def _reach(db: TenantSession, who: Principal) -> set[uuid.UUID] | None:
    """Instructors answer the people they teach. Course managers answer everybody."""
    return None if Cap.COURSE_MANAGE in who.caps else repo.learners_of(db, who.user_id)


def to_answer(db: TenantSession, who: Principal, state: str) -> list[e.ToAnswer]:
    found = store.course_questions(db, user_ids=_reach(db, who), state=state)
    names = repo.people(db, [q.user_id for q in found])
    titles = {v.course_id: v.title for v in repo.versions(db, None, "published")}
    return [
        e.ToAnswer(
            id=q.id, course=titles.get(q.course_id, ""), text=q.text,
            learner=names[q.user_id].display_name, asked_at=q.asked_at, answer=q.answer,
            state=q.state,
        )
        for q in found
    ]  # fmt: skip


def moderate(db: TenantSession, who: Principal, question_id: uuid.UUID, body: e.Moderate) -> None:
    row = rows.one(db, CourseQuestion, question_id, lock=True)
    reach = _reach(db, who)
    if row is None or (reach is not None and row.user_id not in reach):
        raise NotFound("Question not found")
    if row.user_id == who.user_id:
        raise Forbidden("Somebody else must answer your question", code="own_work")
    if body.state == "shown" and not body.answer:
        raise Invalid("Write an answer first", code="answer_missing")
    row.state, row.answer = body.state, body.answer
    row.answered_by_ref, row.answered_at = who.actor_ref, utcnow()
    _event(db, "question.moderated", who, "question", row.id, state=row.state)
