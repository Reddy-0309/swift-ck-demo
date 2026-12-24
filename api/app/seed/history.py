"""A made-up past for one demo client, so that the reports have something to show.

The people are fictional, cannot sign in, and are named after rivers. The numbers come from a
fixed list of random numbers, so every demo shows the same.
"""

from __future__ import annotations

import random
import secrets
import uuid
from datetime import date, datetime, timedelta
from typing import Any

from app.core.db import TenantSession
from app.core.principal import Principal
from app.core.security import hash_password, utcnow
from app.models import (
    CourseStep,
    Enrolment,
    KnowledgeEvent,
    KnowledgeNeed,
    KpiValue,
    Observation,
    StepAttempt,
    StepProgress,
    SurveyAnswer,
    User,
)
from app.repositories import identity
from app.repositories import impact as store
from app.repositories import knowledge as guides_repo
from app.repositories import learn as repo
from app.schemas import impact as i
from app.schemas import learn as s
from app.seed.knowledge import person
from app.seed.learn import _bank, _course, _publish, _show_to_all
from app.services.impact import kpis, surveys, team
from app.services.learn import courses, enrolment

RIVERS = (
    "Ganga Yamuna Kaveri Krishna Godavari Narmada Tapti Mahanadi Sutlej Beas Ravi Chenab Jhelum "
    "Tunga Bhadra Sharavati Netravati Pamba Periyar Vaigai Betwa Chambal Kosi Gandak Teesta Manas "
    "Sone Penna"
).split()
CODE = "DL-DAMAGE"
QUESTIONS: list[dict[str, Any]] = [
    {
        "kind": "single", "prompt": "When do you photograph a damaged parcel?",
        "choices": [{"text": "Before you touch it", "right": True}, {"text": "At the hub"},
                    {"text": "Only if the sender asks"}],
        "explanation": "Later nobody can tell when the damage happened.",
    },
    {
        "kind": "single", "prompt": "Who decides whether a wet parcel travels on?",
        "choices": [{"text": "Your hub", "right": True}, {"text": "You"},
                    {"text": "The receiver"}],
        "explanation": "Your hub knows what is inside and who pays.",
    },
    {
        "kind": "single", "prompt": "What do you write on the damage tag?",
        "choices": [{"text": "What you see", "right": True}, {"text": "Who did it"},
                    {"text": "What it costs"}],
        "explanation": "Write only what you can see.",
    },
]  # fmt: skip
#: How likely a right answer is, before and after. The second question is hard on purpose.
BEFORE, AFTER = (0.45, 0.3, 0.5), (0.9, 0.6, 0.92)
DAMAGED = (4.6, 4.9, 4.4, 4.7, 4.5, 4.8, 4.3, 4.4, 4.1, 3.6, 3.3, 3.1)
COMMENTS = (
    "The photos helped.", "More examples from our own hub, please.", "Short and clear.",
    "I would like it in Kannada.", "Good. The quiz question about wet parcels is confusing.",
)  # fmt: skip


def load(db: TenantSession) -> None:
    if db.tenant_id != "logistics" or repo.course_by_code(db, CODE):
        return
    who, lead, rng = person(db, "designer"), person(db, "admin"), random.Random(14)  # noqa: S311
    guides = {g.key: g.id for g in guides_repo.guides(db)}
    guide = guides["sop-dl-014.damaged-packaging-at-pickup"]
    course_id = _make_course(db, who, guide)
    people = _people(db)
    _measures(db, lead, course_id)
    _rounds(db, rng, course_id, people, guide)
    manager = identity.user_by_login(db, "manager")
    assert manager
    group = {
        "name": "Bengaluru hub", "member_ids": [u.id for u in people[-10:]],
        "teacher_ids": [manager.id],
    }  # fmt: skip
    enrolment.save_group(db, lead, None, s.GroupIn.model_validate(group))
    db.flush()


def _make_course(db: TenantSession, who: Principal, guide: uuid.UUID) -> uuid.UUID:
    bank = _bank(db, who, "Damaged parcels", QUESTIONS)
    quiz = {"kind": "quiz", "pass_percent": 60, "attempts": 5}
    made = _course(
        db, who, CODE, "Damaged parcels", "compliance",
        "What to do when a parcel is torn, wet or crushed.",
        [
            {"title": "What do you know today?", "minutes": 2, "bank_id": bank,
             "body": {**quiz, "measures": "before", "answers": "never"}},
            {"title": "Three steps", "minutes": 4, "guide_ids": [guide],
             "body": {"kind": "lesson", "blocks": [
                 {"type": "list", "items": ["Photograph the damage before you touch the parcel",
                                            "Write what you see on the tag", "Call your hub"]},
                 {"type": "warning", "text": "Never open a parcel that leaks."},
             ]}},
            {"title": "What do you know now?", "minutes": 2, "bank_id": bank,
             "body": {**quiz, "measures": "after"}},
        ],
    )  # fmt: skip
    _publish(db, who, made)
    _show_to_all(db, who, made)
    return made


def _people(db: TenantSession) -> list[User]:
    # Nobody knows this password, so nobody can sign in as one of them.
    hashed, places = hash_password(secrets.token_urlsafe(32)), ("Bengaluru", "Mysuru")
    out = [
        User(
            id=uuid.uuid4(), tenant_id=db.tenant_id, login_id=f"demo.{name.lower()}",
            display_name=f"{name} (demo)", password_hash=hashed, roles=["worker"], status="active",
            department="Office" if n >= 26 else ("Pickup", "Pickup", "Sorting", "Loading")[n % 4],
            location=places[n % 2], language="en",
        )
        for n, name in enumerate(RIVERS)
    ]  # fmt: skip
    db.add_all(out)
    db.flush()
    return out


def _measures(db: TenantSession, lead: Principal, course_id: uuid.UUID) -> None:
    survey = {"questions": [
        {"kind": "rating", "text": "How useful is this course for your work?"},
        {"kind": "text", "text": "What should we change?"},
    ]}  # fmt: skip
    surveys.save(db, lead, course_id, i.SurveyIn.model_validate(survey))
    checklist = {
        "title": "At the pickup", "language": "en", "course_id": course_id,
        "items": [{"text": "Photographs the damage before touching the parcel"},
                  {"text": "Writes the tag"}, {"text": "Calls the hub"}],
    }  # fmt: skip
    team.save_checklist(db, lead, i.ChecklistIn.model_validate(checklist))
    figure = {"code": "DAMAGE", "name": "Parcels that arrive damaged", "unit": "%",
              "better": "down", "course_id": course_id}  # fmt: skip
    kpi = kpis.save(db, lead, i.KpiIn.model_validate(figure), None)
    month = utcnow().date().replace(day=1)
    for value in reversed(DAMAGED):
        month = (month - timedelta(days=1)).replace(day=1)
        db.add(KpiValue(tenant_id=db.tenant_id, kpi_id=kpi, month=month, value=value))
    db.flush()


def _attempt(
    rng: random.Random, e: Enrolment, step: CourseStep, number: int, at: datetime,
    chances: tuple[float, ...],
) -> StepAttempt:  # fmt: skip
    # Some people know more than others. Without that, no question could tell them apart.
    known = rng.choice((-0.35, 0.0, 0.35)) if number == 1 else 0.0
    right = {q["id"]: rng.random() < p + known for q, p in zip(step.frozen, chances, strict=True)}
    score = sum(right.values()) / len(right)
    before = step.body["measures"] == "before"
    return StepAttempt(
        id=uuid.uuid4(), tenant_id=e.tenant_id, enrolment_id=e.id, step_key=step.key,
        step_id=step.id, number=number, completed=True, passed=before or score >= 0.6, score=score,
        seconds=rng.randint(60, 200), started_at=at - timedelta(minutes=3), changed_at=at,
        finished_at=at, counted_at=at,
        state={"right": right, "answers": {}, "drawn": [
            {"id": q["id"], "order": [c["id"] for c in q["choices"]]} for q in step.frozen
        ]},
    )  # fmt: skip


def _rounds(
    db: TenantSession, rng: random.Random, course_id: uuid.UUID, people: list[User],
    guide: uuid.UUID,
) -> None:  # fmt: skip
    version = courses.published(db, course_id)
    assert version
    first, lesson, last = repo.steps(db, [version.id])
    now = utcnow().replace(hour=6, minute=0, second=0, microsecond=0)
    [checklist] = [c for c in team.checklists(db) if c.course_id == course_id]
    boss = identity.user_by_login(db, "manager")
    assert boss
    manager = str(boss.actor_ref)
    for n, u in enumerate(people):
        stuck = n >= len(people) - 3
        begun = now - timedelta(days=24 + n if stuck else 95 - 3.4 * n)
        e = Enrolment(
            id=uuid.uuid4(), tenant_id=db.tenant_id, user_id=u.id, course_id=course_id,
            version_id=version.id, source="staff", started_at=begun, created_at=begun,
            due_on=(begun + timedelta(days=14)).date(),
        )  # fmt: skip
        done = begun + timedelta(days=rng.randint(1, 4), hours=rng.randint(1, 6))
        attempts = [_attempt(rng, e, first, 1, begun + timedelta(minutes=5), BEFORE)]
        if not stuck:
            tries = 1
            attempts.append(_attempt(rng, e, last, tries, done, AFTER))
            while not attempts[-1].passed:
                tries += 1
                again = done + timedelta(minutes=10 * tries)
                attempts.append(_attempt(rng, e, last, tries, again, (1.0, 1.0, 1.0)))
            e.completed_at = done = attempts[-1].finished_at or done
        elif n == len(people) - 1:
            # Fails again and again, and needs somebody's help.
            attempts += [
                _attempt(rng, e, last, k, begun + timedelta(days=k), (0.0, 0.0, 1.0))
                for k in (1, 2, 3)
            ]
        db.add(e)
        db.flush()
        db.add_all(attempts)
        for step, at in ((first, begun), (lesson, done), (last, done)):
            own = [a for a in attempts if a.step_key == step.key]
            finished = not stuck or step is first
            if not own and not finished:
                continue
            db.add(
                StepProgress(
                    tenant_id=db.tenant_id, enrolment_id=e.id, step_key=step.key,
                    completed_at=at if finished else None, seconds=sum(a.seconds for a in own),
                    best_score=max((a.score or 0 for a in own), default=None),
                )
            )  # fmt: skip
        if not stuck:
            _at_work(db, rng, u, begun, done, now, guide, checklist, manager)
    _survey(db, course_id, now.date())
    for what in ("customs-form", "customs-form", "customs-form", "cold-box", "cold-box"):
        db.add(
            KnowledgeNeed(
                id=uuid.uuid4(), tenant_id=db.tenant_id, language="en", channel="app",
                reason="NO_APPROVED_MATCH", context={"task_id": what},
                at=now - timedelta(days=rng.randint(1, 80)),
            )
        )  # fmt: skip
    db.flush()


def _at_work(
    db: TenantSession, rng: random.Random, u: User, begun: datetime, done: datetime,
    now: datetime, guide: uuid.UUID, checklist: i.ChecklistOut, manager: str,
) -> None:  # fmt: skip
    """What the manager saw and which guides were opened, before and after."""

    def seen(day: date, chance: float) -> Observation:
        return Observation(
            id=uuid.uuid4(), tenant_id=db.tenant_id, checklist_id=checklist.id, user_id=u.id,
            subject_ref=str(u.actor_ref), observer_ref=manager, day=day, note="",
            created_at=now,
            results={x.key: "yes" if rng.random() < chance else "no" for x in checklist.items},
        )  # fmt: skip

    def opened(at: datetime) -> KnowledgeEvent:
        return KnowledgeEvent(
            id=uuid.uuid4(), tenant_id=db.tenant_id, schema_version="1.0",
            event_name="knowledge.viewed", actor=str(u.actor_ref), at=at, channel="app",
            context={"asked": "guide"}, object_id=str(guide), object_version=1, language="en",
            outcome="answer",
        )  # fmt: skip

    if rng.random() < 0.7:
        db.add(seen((begun - timedelta(days=rng.randint(1, 6))).date(), 0.4))
    after = done + timedelta(days=rng.randint(3, 9))
    if after < now and rng.random() < 0.8:
        db.add(seen(after.date(), 0.8))
    if rng.random() < 0.35:
        db.add(opened(begun - timedelta(days=rng.randint(1, 20))))
    for _ in range(rng.choice((0, 0, 1, 2))):
        if (at := done + timedelta(days=rng.randint(1, 25), hours=rng.randint(1, 9))) < now:
            db.add(opened(at))


def _survey(db: TenantSession, course_id: uuid.UUID, today: date) -> None:
    survey = store.survey(db, course_id)
    assert survey
    rating, text = (q["key"] for q in survey.questions)
    for batch in range(5):
        for k in range(5):
            answers: dict[str, Any] = {rating: (3, 4, 4, 5, 5, 5, 3, 4, 5, 4)[(5 * batch + k) % 10]}
            if k == 0:
                answers[text] = COMMENTS[batch]
            db.add(
                SurveyAnswer(
                    id=uuid.uuid4(), tenant_id=db.tenant_id, survey_id=survey.id, answers=answers,
                    released_on=today - timedelta(days=5 + 20 * batch),
                )
            )  # fmt: skip
