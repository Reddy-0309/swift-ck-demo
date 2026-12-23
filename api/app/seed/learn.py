"""Demonstration courses, made with the same services that people use.

The package, the video and the questions were written for this demo. Nothing here is a client's.
"""

from __future__ import annotations

import io
import uuid
import zipfile
from typing import Any

from app.adapters.storage import private_storage
from app.core.db import TenantSession
from app.core.principal import Principal
from app.core.security import sha256_hex, utcnow
from app.models import Course, Courseware, Upload, Video
from app.repositories import knowledge as guides_repo
from app.repositories import learn as repo
from app.schemas import learn as s
from app.seed.knowledge import CONTENT, person
from app.services.learn import courses, courseware, enrolment, questions, videos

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
    enrolment.save_rule(db, person(db, "admin"), None, s.RuleIn.model_validate(rule))
    return True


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
