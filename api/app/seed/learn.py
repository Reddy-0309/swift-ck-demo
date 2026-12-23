"""Demonstration courses, made with the same services that people use.

The package, the video and the questions were written for this demo. Nothing here is a client's.
"""

from __future__ import annotations

import io
import uuid
import zipfile
from datetime import datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from app.adapters.storage import private_storage
from app.core.config import get_settings
from app.core.db import TenantSession
from app.core.principal import Principal
from app.core.security import sha256_hex, utcnow
from app.models import Course, Courseware, Organisation, Upload, User, Video
from app.repositories import identity
from app.repositories import knowledge as guides_repo
from app.repositories import learn as repo
from app.schemas import awards, engagement, external, training
from app.schemas import branding as look
from app.schemas import learn as s
from app.seed.knowledge import CONTENT, person
from app.services import branding, sso
from app.services.learn import courses, courseware, enrolment, questions, skills, videos
from app.services.learn import engagement as extras
from app.services.learn import training as sessions

CAPTIONS = """WEBVTT

00:00.000 --> 00:05.000
Before you ride: four checks, two minutes.

00:05.000 --> 00:10.000
Tyres. Press each tyre. It must not give under your thumb.

00:10.000 --> 00:15.000
Brakes. Roll forward and stop once with each brake.

00:15.000 --> 00:20.000
Lights. Look at the front, the back and both indicators.

00:20.000 --> 00:25.000
Load. Strap the box. Nothing may hang over the wheels.
"""

PICKUP: list[dict[str, Any]] = [
    {
        "kind": "single", "prompt": "The tape on a parcel is torn. What do you do first?",
        "choices": [{"text": "Photograph it before you touch it", "right": True},
                    {"text": "Tape it again"}, {"text": "Take it and tell nobody"}],
        "explanation": "The photo shows that the damage was there before you came.",
    },
    {
        "kind": "multiple", "prompt": "What must match before you take a parcel?", "points": 2,
        "choices": [{"text": "The name on the label", "right": True},
                    {"text": "The order number", "right": True},
                    {"text": "The colour of the box"}],
        "explanation": "Name and order number identify the parcel. The box may be any colour.",
    },
    {
        "kind": "single", "prompt": "The address feels unsafe. What do you do?",
        "choices": [{"text": "Leave and call your hub", "right": True},
                    {"text": "Go in quickly"}, {"text": "Ask a stranger to go"}],
        "explanation": "No parcel is worth an injury.",
    },
]  # fmt: skip
SALES: list[dict[str, Any]] = [
    {
        "kind": "single", "prompt": "A customer says: it costs too much. What do you ask first?",
        "choices": [{"text": "What are you comparing it with?", "right": True},
                    {"text": "Do you want a discount?"}, {"text": "Do you want a cheaper one?"}],
        "explanation": "First find out what the customer needs.",
    },
]  # fmt: skip


def load(db: TenantSession) -> int:
    """Add the courses of this organisation, unless it already has some."""
    make = {"logistics": _logistics, "retail": _retail}.get(db.tenant_id)
    if make is None or repo.every(db, Course):
        return 0
    return make(db, person(db, "designer"))


def finish(db: TenantSession) -> bool:
    """Publish what waits for the package and the video. False while the worker is busy."""
    first = repo.course_by_code(db, "DL-START") if db.tenant_id == "logistics" else None
    ride = repo.course_by_code(db, "DL-RIDE")
    if first is None or ride is None or courses.published(db, first.id):
        return True
    [package], [video] = repo.every(db, Courseware), repo.every(db, Video)
    if package.status != "ready" or video.status != "ready":
        return False
    who = person(db, "designer")
    videos.save_captions(db, who, video.id, language="en", text=CAPTIONS)
    _publish(db, who, first.id)
    _publish(db, who, ride.id)
    _show_to_all(db, who, ride.id)
    rule = {
        "name": "New delivery associates", "course_id": first.id, "due_days": 14,
        "work_roles": ["delivery_associate", "hub_supervisor"],
    }  # fmt: skip
    admin = person(db, "admin")
    enrolment.save_rule(db, admin, None, s.RuleIn.model_validate(rule))
    _awards(db, admin, first.id, ride.id)
    _hub_day(db, who, admin)
    _extras(db, admin)
    _look(db, admin)
    return True


def _awards(db: TenantSession, who: Principal, first: uuid.UUID, ride: uuid.UUID) -> None:
    def skill(name: str, text: str, **needs: int) -> uuid.UUID:
        body = {
            "name": name, "description": text,
            "needs": [{"work_role": role, "level": level} for role, level in needs.items()],
        }  # fmt: skip
        return skills.save(db, who, None, awards.SkillIn.model_validate(body))

    pickup = skill(
        "Safe pickup", "Checks parcels, reports damage.", delivery_associate=2, hub_supervisor=3
    )
    vehicle = skill(
        "Vehicle check", "Finds a fault before riding.", delivery_associate=1, hub_supervisor=1
    )
    for course_id, months, skill_id, level in ((first, None, pickup, 2), (ride, 12, vehicle, 1)):
        skills.set_outcomes(
            db, who, course_id,
            awards.Outcomes(
                certificate=awards.CertificateRuleIn(months=months),
                skills=[awards.SkillLevel(skill_id=skill_id, level=level)],
            ),
        )  # fmt: skip


def _hub_day(db: TenantSession, designer: Principal, admin: Principal) -> None:
    course_id = _course(
        db, designer, "DL-HUB", "A day at the hub", "onboarding",
        "Read the page, then practise with an instructor.",
        [
            {"title": "What you will practise", "minutes": 3,
             "body": {"kind": "lesson", "blocks": [
                 {"type": "list",
                  "items": ["Lifting with your legs", "Loading a two-wheeler",
                            "Using the fire point"]},
                 {"type": "note", "text": "Wear closed shoes."},
             ]}},
            {"title": "Practice", "minutes": 120,
             "body": {"kind": "session", "note": "Bring your ID card."}},
        ],
    )  # fmt: skip
    _publish(db, designer, course_id)
    _show_to_all(db, designer, course_id)
    org, trainer = identity.organisation(db), identity.user_by_login(db, "trainer")
    assert isinstance(org, Organisation) and isinstance(trainer, User)
    [step] = [x for x in sessions.choices(db).steps if x.course_id == course_id]
    zone = ZoneInfo(org.timezone)
    today = utcnow().astimezone(zone).date()
    for days, title, where, seats in (
        (3, "Morning group", {"place": "Peenya hub, training room"}, 12),
        (5, "Online question time", {"meeting_url": "https://meet.example.com/hub-day"}, 30),
    ):
        starts = datetime.combine(today + timedelta(days=days), time(10, 0), zone)
        plan = {
            "course_id": course_id, "step_key": step.step_key, "title": title, "capacity": seats,
            "instructor_id": trainer.id, "starts_at": starts,
            "ends_at": starts + timedelta(hours=2), **where,
        }  # fmt: skip
        sessions.plan(db, admin, training.SessionNew.model_validate(plan))


def _extras(db: TenantSession, who: Principal) -> None:
    extras.set_extras(
        db, who,
        engagement.Extras(rewards=True, leaderboard=True, feed=True, questions=True, row_version=0),
    )  # fmt: skip
    card = {
        "title": "Two seconds for your tyres", "language": "en",
        "text": "Press both tyres with your thumb before the first ride. "
                "A soft tyre makes braking longer.",
        "question": {
            "kind": "single", "prompt": "How often do you check your tyres?",
            "choices": [{"text": "Before the first ride of the day", "right": True},
                        {"text": "Once a month"}],
            "explanation": "Tyres lose air overnight.",
        },
    }  # fmt: skip
    card_id = extras.save_card(db, who, None, engagement.CardIn.model_validate(card))
    db.flush()
    [row] = [c for c in extras.cards(db) if c.id == card_id]
    extras.move_card(
        db, who, card_id, engagement.CardMove(state="published", row_version=row.row_version)
    )


def _look(db: TenantSession, who: Principal) -> None:
    words = {
        "heading": "Navdhara Road School",
        "welcome": "Short lessons for your first weeks and for every day after.",
        "help": "Lost your password? Ask your hub supervisor.",
    }
    body = {
        "brand_colour": "#1F4E79", "accent_colour": "#0F5C5C", "words": {"en": words},
        "sender_name": "Navdhara Road School", "row_version": 0,
    }  # fmt: skip
    branding.save(db, who, look.BrandingIn.model_validate(body))
    # The Keycloak of docker-compose.yml. It knows one fictional person.
    if get_settings().private_origin_map:
        sso.save(
            db, who,
            external.SsoIn(
                issuer="http://localhost:8180/realms/swift-dev", client_id="swift-platform",
                domains=["example.com"], create_accounts=True, enabled=True,
            ),
        )  # fmt: skip


def _upload(db: TenantSession, who: Principal, kind: str, name: str, data: bytes) -> uuid.UUID:
    digest = sha256_hex(data)
    key = f"{db.tenant_id}/files/{digest}"
    media_type = "video/mp4" if kind == "video" else "application/zip"
    private_storage().put(key, data, media_type)
    row = Upload(
        id=uuid.uuid4(), tenant_id=db.tenant_id, created_by_ref=who.actor_ref, kind=kind,
        filename=name, size=len(data), sha256=digest, status="ready", multipart_id="",
        quarantine_key=key, object_key=key, media_type=media_type, created_at=utcnow(),
    )  # fmt: skip
    db.add(row)
    db.flush()
    return row.id


def _package(db: TenantSession, who: Principal) -> Courseware:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for path in sorted((CONTENT / "parcels").iterdir()):
            # A fixed date, so the same files always make the same package.
            z.writestr(zipfile.ZipInfo(path.name, (2026, 1, 1, 0, 0, 0)), path.read_bytes())
    upload = _upload(db, who, "package", "handling-parcels.zip", out.getvalue())
    return courseware.add(db, who, upload_id=upload, title="Handling parcels (demo)")


def _bank(db: TenantSession, who: Principal, title: str, rows: list[dict[str, Any]]) -> uuid.UUID:
    body = s.BankIn.model_validate({"title": title, "language": "en", "questions": rows})
    return questions.save_bank(db, who, None, body).id


def _course(
    db: TenantSession, who: Principal, code: str, title: str, track: str, description: str,
    steps: list[dict[str, Any]],
) -> uuid.UUID:  # fmt: skip
    course = courses.create(db, who, code=code, title=title, language="en", track=track)
    draft = courses.shown(db, course.id).draft
    assert draft is not None
    body = s.VersionIn.model_validate(
        {
            "title": title, "description": description, "language": "en", "steps": steps,
            "ordered": draft.ordered, "row_version": draft.row_version,
        }
    )  # fmt: skip
    courses.save(db, who, draft.id, body)
    return course.id


def _publish(db: TenantSession, who: Principal, course_id: uuid.UUID) -> None:
    db.flush()
    draft = courses.shown(db, course_id).draft
    assert draft is not None
    courses.publish(db, who, draft.id, draft.row_version)


def _show_to_all(db: TenantSession, who: Principal, course_id: uuid.UUID) -> None:
    db.flush()
    now = courses.shown(db, course_id)
    courses.change(
        db, who, course_id, track=now.track, visibility="catalogue", requires=[], group_ids=[],
        row_version=now.row_version,
    )  # fmt: skip


def _logistics(db: TenantSession, who: Principal) -> int:
    guides = {g.key: g.id for g in guides_repo.guides(db)}
    _course(
        db, who, "DL-START", "Your first week on the road", "onboarding",
        "Pick up parcels safely and know what to do when something is wrong.",
        [
            {
                "title": "Before your shift", "minutes": 5,
                "guide_ids": [
                    guides["sop-dl-014.standard-parcel-pickup"],
                    guides["sop-dl-014.damaged-packaging-at-pickup"],
                ],
                "body": {"kind": "lesson", "blocks": [
                    {"type": "heading", "text": "What you take with you"},
                    {"type": "list", "items": ["Your phone, charged", "Your ID card",
                                               "Gloves and a rain cover"]},
                    {"type": "warning", "text": "Do not ride when you are ill or very tired. "
                                                "Tell your hub."},
                    {"type": "text", "text": "The guides below are the same ones that you can "
                                             "search during work."},
                ]},
            },
            {"title": "Handling parcels", "minutes": 4, "courseware_id": _package(db, who).id,
             "body": {"kind": "package"}},
            {"title": "Check what you know", "minutes": 3,
             "bank_id": _bank(db, who, "Pickup", PICKUP),
             "body": {"kind": "quiz", "pass_percent": 70, "answers": "when_done"}},
            {"title": "Describe a difficult pickup", "minutes": 10, "required": False,
             "body": {"kind": "assignment", "pass_percent": 50,
                      "instructions": "Think of a pickup that could go wrong. Write what you see, "
                                      "what you do, and whom you call.",
                      "rubric": [{"title": "Sees the danger", "points": 5},
                                 {"title": "Calls the right person", "points": 5}]}},
        ],
    )  # fmt: skip
    upload = _upload(
        db, who, "video", "before-you-ride.mp4", (CONTENT / "before-you-ride.mp4").read_bytes()
    )
    video = videos.add(db, who, upload_id=upload, title="Before you ride", watermark=True)
    _course(
        db, who, "DL-RIDE", "Check your vehicle in two minutes", "compliance",
        "A short video. Repeat it whenever you change vehicles.",
        [
            {"title": "Before you ride", "minutes": 1, "video_id": video.id,
             "body": {"kind": "video", "watch_percent": 80, "questions": [{
                 "kind": "single", "at": 12, "prompt": "A tyre gives under your thumb. What now?",
                 "choices": [{"text": "Do not ride. Pump it or change it.", "right": True},
                             {"text": "Ride slowly"}],
                 "explanation": "A soft tyre makes braking longer.",
             }]}},
        ],
    )  # fmt: skip
    return 2


def _retail(db: TenantSession, who: Principal) -> int:
    course = _course(
        db, who, "RT-ASK", "Ask before you advise", "sales",
        "How to find out what a customer needs, in three questions.",
        [
            {"title": "Three questions", "minutes": 3, "body": {"kind": "lesson", "blocks": [
                {"type": "list", "items": ["What will you use it for?", "What do you use today?",
                                           "What bothers you about it?"]},
                {"type": "note", "text": "Let the customer finish. Then repeat what you heard."},
            ]}},
            {"title": "Try it", "minutes": 2, "bank_id": _bank(db, who, "Asking", SALES),
             "body": {"kind": "quiz", "pass_percent": 100, "answers": "always"}},
        ],
    )  # fmt: skip
    _publish(db, who, course)
    return 1
