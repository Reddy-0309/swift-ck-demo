# ruff: noqa: E501
"""Demonstration learning content: courses, hosted sample packages, learners and results.

Everything here is synthetic. It builds on whatever programmes and people the platform seed made,
so it can also be added to a database that already exists (``seed_lms_if_empty``).
"""

from __future__ import annotations

import random
from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.security import hash_password
from app.models import (
    LmsAssignment,
    LmsCertificate,
    LmsCourse,
    LmsCourseStatus,
    LmsEnrolment,
    LmsItem,
    LmsItemKind,
    Organisation,
    OrgKind,
    Programme,
    User,
    utcnow,
)
from app.services.lms import packages, samples, tracking

DEMO_PASSWORD = "demo1234"

# Standard each organisation's hosted sample uses, so every standard appears in the demo.
SAMPLE_FOR = {
    "logistics": "scorm12",
    "manufacturing": "scorm2004",
    "bank": "cmi5",
    "retail": "xapi",
    "egov": "scorm12",
}

LEARNERS = [
    "Aarav Nair",
    "Diya Menon",
    "Kabir Shah",
    "Ishita Rao",
    "Rohit Verma",
    "Meera Pillai",
    "Sanjay Gupta",
    "Tara Iyer",
    "Vikas Reddy",
    "Anjali Das",
    "Neel Kapoor",
    "Pooja Hegde",
    "Harish Kumar",
    "Leela Bhat",
    "Omar Siddiqui",
    "Sneha Joshi",
    "Yash Patel",
    "Zoya Khan",
]  # fictional names; no real people

QUESTIONS = [
    {
        "id": "q1",
        "prompt": "Where do you find the current instructions for a task?",
        "options": [
            {"id": "a", "text": "In the approved guide shown for the task"},
            {"id": "b", "text": "From a colleague's memory of how it used to be done"},
            {"id": "c", "text": "In an old printout kept at the desk"},
        ],
        "correct": ["a"],
        "explanation": "Only approved, in-date guides are current. Anything else may be out of date.",
    },
    {
        "id": "q2",
        "prompt": "A guide you opened is marked as withdrawn. What do you do?",
        "options": [
            {"id": "a", "text": "Follow it anyway if you remember it well"},
            {"id": "b", "text": "Stop and ask your supervisor for the current guide"},
            {"id": "c", "text": "Make up the steps from similar tasks"},
        ],
        "correct": ["b"],
        "explanation": "A withdrawn guide is no longer approved. Your supervisor can point you to the current one.",
    },
    {
        "id": "q3",
        "prompt": "Select every step that belongs in a safe start to a task.",
        "options": [
            {"id": "a", "text": "Check the guide is approved and in date"},
            {"id": "b", "text": "Read the warnings before the steps"},
            {"id": "c", "text": "Skip the checks when you are in a hurry"},
        ],
        "correct": ["a", "b"],
        "explanation": "Checks and warnings come first, especially when you are busy.",
    },
]


def _blocks(title: str, minutes: int) -> dict:
    return {
        "blocks": [
            {"type": "heading", "text": title},
            {
                "type": "text",
                "text": f"This lesson takes about {minutes} minutes. It covers what you need before "
                "you start, the steps in order, and what to do when something is not as expected.",
            },
            {
                "type": "list",
                "items": [
                    "Check the guide for your task is approved and in date.",
                    "Read any warnings before the first step.",
                    "If the situation does not match the guide, stop and ask for help.",
                ],
            },
            {
                "type": "callout",
                "text": "On the job, open the guide linked below instead of relying on memory.",
            },
        ]
    }


def seed_lms_if_empty(db: Session) -> bool:
    if db.scalar(select(func.count()).select_from(LmsCourse)):
        return False
    seed_lms(db)
    return True


def seed_lms(db: Session) -> None:
    rng = random.Random(2026)
    pw = hash_password(DEMO_PASSWORD)  # one hash for every synthetic learner
    orgs = db.scalars(select(Organisation).where(Organisation.kind == OrgKind.CLIENT)).all()
    for org in orgs:
        learners = _learners(db, org.key, pw, rng)
        courses = _courses(db, org.key)
        db.flush()
        for course, due_days in courses:
            if course.status != LmsCourseStatus.PUBLISHED:
                continue
            _enrol_and_progress(db, course, learners, due_days, rng)
    db.flush()


def _learners(db: Session, org: str, pw: str, rng: random.Random) -> list[User]:
    workers = list(
        db.scalars(select(User).where(User.tenant_id == org, User.active).order_by(User.username))
    )
    workers = [u for u in workers if "worker" in (u.roles or [])]
    roles = sorted({u.work_role for u in workers if u.work_role}) or ["associate"]
    names = LEARNERS[:]
    rng.shuffle(names)
    for n, name in enumerate(names[:8], 1):
        u = User(
            tenant_id=org,
            username=f"learner{n}.{org}",
            display_name=name,
            password_hash=pw,
            roles=["worker"],
            work_role=roles[n % len(roles)],
        )
        db.add(u)
        workers.append(u)
    db.flush()
    return workers


def _courses(db: Session, org: str) -> list[tuple[LmsCourse, int | None]]:
    out: list[tuple[LmsCourse, int | None]] = []
    now = utcnow()

    def course(code, title, summary, category, status, **kw) -> LmsCourse:
        c = LmsCourse(
            tenant_id=org,
            code=code,
            title=title,
            summary=summary,
            category=category,
            status=status,
            published_at=now - timedelta(days=70) if status == LmsCourseStatus.PUBLISHED else None,
            **kw,
        )
        db.add(c)
        db.flush()
        return c

    def item(c, n, kind, title, minutes, **kw) -> None:
        db.add(
            LmsItem(
                course_id=c.id,
                tenant_id=org,
                ordinal=n,
                kind=kind,
                title=title,
                minutes=minutes,
                **kw,
            )
        )

    # 1. The programme, as a course: one lesson per module, each linked to its approved guides.
    prog = db.scalar(select(Programme).where(Programme.tenant_id == org).order_by(Programme.code))
    if prog is not None:
        c = course(
            "essentials",
            prog.title,
            prog.summary,
            "Onboarding",
            LmsCourseStatus.PUBLISHED,
            pass_mark=70,
            programme_code=prog.code,
        )
        n = 0
        for m in prog.modules:
            n += 1
            title = m.titles.get("en") or next(iter(m.titles.values()), m.code)
            item(
                c,
                n,
                LmsItemKind.LESSON,
                title,
                m.minutes,
                config=_blocks(title, m.minutes),
                task_ids=m.task_ids,
                object_keys=m.object_keys,
            )
        item(
            c, n + 1, LmsItemKind.QUIZ, "Check what you learned", 6, config={"questions": QUESTIONS}
        )
        db.add(LmsAssignment(course_id=c.id, tenant_id=org, audience="all", due_days=30))
        out.append((c, 30))

    # 2. A hosted package, to show SCORM / xAPI / cmi5 content running inside the platform.
    kind = SAMPLE_FOR.get(org, "scorm12")
    data = samples.SAMPLES[kind]()
    pkg = packages.store_package(
        db, tenant_id=org, data=data, filename=f"sample-{kind}.zip", user_id=None
    )
    c = course(
        "refresher",
        "Working from approved guidance: refresher",
        "A short hosted module from your content team, followed by a check.",
        "Refresher",
        LmsCourseStatus.PUBLISHED,
        pass_mark=80,
        self_enrol=True,
    )
    item(c, 1, LmsItemKind.PACKAGE, pkg.title, 10, package_id=pkg.id, config={})
    item(
        c,
        2,
        LmsItemKind.LINK,
        "Read the safety notice",
        3,
        config={"url": "https://example.org/synthetic/safety-notice", "note": "Synthetic page."},
    )
    db.add(LmsAssignment(course_id=c.id, tenant_id=org, audience="all", due_days=14))
    out.append((c, 14))

    # 3. Work in progress, so the builder has a draft to show.
    d = course(
        "new-starter-pathway",
        "New starter pathway",
        "Draft: first-week course for new colleagues.",
        "Onboarding",
        LmsCourseStatus.DRAFT,
    )
    item(d, 1, LmsItemKind.LESSON, "Welcome", 4, config=_blocks("Welcome", 4))
    out.append((d, None))
    return out


def _enrol_and_progress(
    db: Session,
    course: LmsCourse,
    learners: list[User],
    due_days: int | None,
    rng: random.Random,
) -> None:
    now = utcnow()
    items = list(
        db.scalars(select(LmsItem).where(LmsItem.course_id == course.id).order_by(LmsItem.ordinal))
    )
    for u in learners:
        roll = rng.random()
        window = due_days or 30
        age = rng.randint(3, 75) if rng.random() < 0.2 else rng.randint(3, max(4, window - 2))
        enrolled_at = now - timedelta(days=age)
        e = LmsEnrolment(
            tenant_id=course.tenant_id,
            course_id=course.id,
            user_id=u.id,
            source="rule",
            due_at=enrolled_at + timedelta(days=due_days) if due_days else None,
            enrolled_at=enrolled_at,
        )
        db.add(e)
        db.flush()
        if roll < 0.2:
            continue  # not started
        upto = rng.randint(1, max(1, len(items) - 1)) if roll < 0.55 else len(items)
        start = enrolled_at + timedelta(days=rng.randint(0, min(6, max(0, age - 2))))
        e.started_at = start
        e.status = "in_progress"
        for n, it in enumerate(items[:upto]):
            att = tracking.get_attempt(db, e, it)
            at = start + timedelta(days=n, hours=rng.randint(0, 6))
            if it.kind in {LmsItemKind.QUIZ, LmsItemKind.PACKAGE}:
                score = float(rng.choice([67, 80, 87, 93, 100]))
                passed = score >= course.pass_mark
                att.status = "passed" if passed else "failed"
                att.score, att.passed = score, passed
                att.tries = 1
                if it.kind == LmsItemKind.QUIZ:
                    att.data = {
                        "last_score": score,
                        "results": [
                            {"id": q["id"], "correct": rng.random() < score / 100}
                            for q in QUESTIONS
                        ],
                    }
            else:
                att.status, att.passed = "completed", None
            att.seconds = rng.randint(120, 900)
            att.completed_at = at if att.status in tracking.DONE else None
            att.started_at = at
            att.updated_at = at
        e.last_activity_at = start + timedelta(days=upto)
        tracking.refresh_enrolment(db, e)
        if e.status == "completed":
            done_at = start + timedelta(days=upto, hours=2)
            e.completed_at = e.last_activity_at = done_at
            cert = db.scalar(select(LmsCertificate).where(LmsCertificate.enrolment_id == e.id))
            if cert:
                cert.issued_at = done_at
