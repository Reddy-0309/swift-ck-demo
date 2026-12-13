# ruff: noqa: E501, F811
"""Groups, learning paths, prerequisites, big uploads, video, multi-part SCORM, reminders,
renewals, reports, people import, single sign-on and branding."""

from __future__ import annotations

import base64
import time
from datetime import timedelta

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from sqlalchemy import select

from app.core.db import SessionLocal
from app.models import (
    LmsCertificate,
    LmsEnrolment,
    User,
    utcnow,
)
from app.services import sso
from app.services.lms import samples
from tests.test_lms import (  # noqa: F401  (fixtures)
    LESSON,
    QUIZ,
    add,
    client,
    lead,
    login,
    make_course,
    rider,
    supervisor,
)


def people(client, lead) -> list[dict]:
    return client.get("/api/lms/people", headers=lead).json()


def publish(client, lead, cid) -> dict:
    r = client.post(f"/api/lms/courses/{cid}/publish", headers=lead)
    assert r.status_code == 200, r.text
    return r.json()


def simple_course(client, lead, title, **extra) -> dict:
    course = make_course(client, lead, title, **extra)
    add(client, lead, course["id"], "lesson", "Read", LESSON, minutes=5)
    return course


def rider_id(client, lead) -> str:
    me = client.get("/api/auth/me", headers=login(client, "arjun.rider", "logistics")).json()
    return me["user_id"]


# --------------------------------------------------------------------------- groups


def test_groups_assign_courses_to_members_only(client, lead, rider):
    uid = rider_id(client, lead)
    others = [p["id"] for p in people(client, lead) if p["id"] != uid][:2]
    g = client.post(
        "/api/lms/groups", json={"name": "Store 14", "user_ids": [uid]}, headers=lead
    ).json()
    assert g["members"] == 1
    assert (
        client.post("/api/lms/groups", json={"name": "Store 14"}, headers=lead).status_code == 409
    )
    course = simple_course(client, lead, "Store 14 briefing")
    publish(client, lead, course["id"])
    r = client.post(
        f"/api/lms/courses/{course['id']}/assignments",
        json={"audience": "group", "value": g["id"], "due_days": 7},
        headers=lead,
    )
    assert r.status_code == 201 and r.json()["enrolled"] == 1
    mine = client.get("/api/learn/courses", headers=rider).json()
    assert any(c["title"] == "Store 14 briefing" for c in mine["assigned"])
    # someone added to the group later is enrolled straight away
    other_group = client.post(
        f"/api/lms/groups/{g['id']}/members", json={"user_ids": others}, headers=lead
    )
    assert other_group.status_code == 200 and other_group.json()["added"] == len(others)
    detail = client.get(f"/api/lms/courses/{course['id']}", headers=lead).json()
    assert detail["assignments"][0]["label"] == "Store 14"
    # deleting the group removes its rule
    assert client.delete(f"/api/lms/groups/{g['id']}", headers=lead).status_code == 204
    assert client.get(f"/api/lms/courses/{course['id']}", headers=lead).json()["assignments"] == []
    assert (
        client.post(
            f"/api/lms/courses/{course['id']}/assignments",
            json={"audience": "group", "value": "nope"},
            headers=lead,
        ).status_code
        == 404
    )


def test_group_names_stay_inside_an_organisation(client, lead, rider):
    assert client.get("/api/lms/groups", headers=rider).status_code == 403
    other = login(client, "divya.lnd", "retail")
    assert (
        client.post("/api/lms/groups", json={"name": "Night shift"}, headers=other).status_code
        == 201
    )
    assert (
        client.post("/api/lms/groups", json={"name": "Night shift"}, headers=lead).status_code
        == 201
    )
    mine = [g["name"] for g in client.get("/api/lms/groups", headers=lead).json()]
    assert mine.count("Night shift") == 1


# --------------------------------------------------------------------------- paths and prerequisites


def finish(client, rider, cid) -> None:
    course = client.get(f"/api/learn/courses/{cid}", headers=rider).json()
    for it in course["items"]:
        r = client.post(f"/api/learn/items/{it['id']}/complete", headers=rider)
        assert r.status_code == 200, r.text


def test_prerequisites_lock_a_course_until_the_first_is_done(client, lead, rider):
    uid = rider_id(client, lead)
    first = simple_course(client, lead, "Basics first")
    second = simple_course(client, lead, "Advanced second")
    publish(client, lead, first["id"])
    publish(client, lead, second["id"])
    r = client.patch(
        f"/api/lms/courses/{second['id']}",
        json={"prerequisite_ids": [first["id"]]},
        headers=lead,
    )
    assert r.json()["prerequisite_ids"] == [first["id"]]
    # a course cannot wait on itself or on something that waits on it
    assert (
        client.patch(
            f"/api/lms/courses/{first['id']}",
            json={"prerequisite_ids": [second["id"]]},
            headers=lead,
        ).status_code
        == 422
    )
    assert (
        client.patch(
            f"/api/lms/courses/{first['id']}",
            json={"prerequisite_ids": [first["id"]]},
            headers=lead,
        ).status_code
        == 422
    )
    client.post(f"/api/lms/courses/{first['id']}/enrol", json={"user_ids": [uid]}, headers=lead)
    client.post(f"/api/lms/courses/{second['id']}/enrol", json={"user_ids": [uid]}, headers=lead)
    view = client.get(f"/api/learn/courses/{second['id']}", headers=rider).json()
    assert view["blocked_by"][0]["title"] == "Basics first"
    assert all(i["locked"] for i in view["items"])
    step = view["items"][0]["id"]
    blocked = client.post(f"/api/learn/items/{step}/complete", headers=rider)
    assert blocked.status_code == 409 and "Basics first" in blocked.json()["error"]["message"]
    finish(client, rider, first["id"])
    assert (
        client.get(f"/api/learn/courses/{second['id']}", headers=rider).json()["blocked_by"] == []
    )
    assert client.post(f"/api/learn/items/{step}/complete", headers=rider).status_code == 200


def test_ordered_path_makes_each_course_wait_for_the_last(client, lead, rider):
    uid = rider_id(client, lead)
    a = simple_course(client, lead, "Path step one")
    b = simple_course(client, lead, "Path step two")
    for c in (a, b):
        publish(client, lead, c["id"])
    g = client.post(
        "/api/lms/groups", json={"name": "Path crew", "user_ids": [uid]}, headers=lead
    ).json()
    path = client.post(
        "/api/lms/paths",
        json={"title": "Starter path", "course_ids": [a["id"], b["id"]], "sequential": True},
        headers=lead,
    )
    assert path.status_code == 201, path.text
    pid = path.json()["id"]
    r = client.post(
        f"/api/lms/paths/{pid}/assignments",
        json={"audience": "group", "value": g["id"], "due_days": 20},
        headers=lead,
    )
    assert r.status_code == 201 and r.json()["enrolled"] == 2
    mine = client.get("/api/learn/paths", headers=rider).json()
    row = next(p for p in mine if p["id"] == pid)
    assert [c["title"] for c in row["courses"]] == ["Path step one", "Path step two"]
    assert row["courses"][1]["blocked_by"][0]["title"] == "Path step one"
    finish(client, rider, a["id"])
    row = next(p for p in client.get("/api/learn/paths", headers=rider).json() if p["id"] == pid)
    assert row["done"] == 1 and row["courses"][1]["blocked_by"] == []
    # adding a course to the path extends the rule to it
    c3 = simple_course(client, lead, "Path step three")
    publish(client, lead, c3["id"])
    p = client.patch(
        f"/api/lms/paths/{pid}", json={"course_ids": [a["id"], b["id"], c3["id"]]}, headers=lead
    )
    assert len(p.json()["courses"]) == 3 and p.json()["rules"][0]["label"] == "Path crew"
    assert client.delete(f"/api/lms/paths/{pid}", headers=lead).status_code == 204


# --------------------------------------------------------------------------- big files


def send_in_pieces(client, lead, data: bytes, name: str, purpose: str, cid: str) -> dict:
    start = client.post(
        "/api/lms/uploads",
        json={"filename": name, "size": len(data), "purpose": purpose},
        headers=lead,
    )
    assert start.status_code == 201, start.text
    info = start.json()
    size = info["chunk_bytes"]
    for i in range(info["chunks"]):
        piece = data[i * size : (i + 1) * size]
        r = client.put(
            f"/api/lms/uploads/{info['id']}/chunks/{i}",
            content=piece,
            headers={**lead, "Content-Type": "application/octet-stream"},
        )
        assert r.status_code == 200, r.text
    return client.post(
        f"/api/lms/uploads/{info['id']}/finish", json={"course_id": cid, "minutes": 9}, headers=lead
    )


def test_a_package_can_arrive_in_pieces(client, lead, monkeypatch):
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "upload_chunk_bytes", 512)
    course = make_course(client, lead, "Chunked package")
    data = samples.scorm2004("Chunked module")
    assert len(data) > 1024
    r = send_in_pieces(client, lead, data, "mod.zip", "package", course["id"])
    assert r.status_code == 201, r.text
    assert r.json()["items"][0]["package"]["standard"] == "scorm2004"
    # missing pieces are refused
    start = client.post(
        "/api/lms/uploads",
        json={"filename": "x.zip", "size": len(data), "purpose": "package"},
        headers=lead,
    ).json()
    bad = client.post(
        f"/api/lms/uploads/{start['id']}/finish", json={"course_id": course["id"]}, headers=lead
    )
    assert bad.status_code == 409
    wrong = client.put(f"/api/lms/uploads/{start['id']}/chunks/0", content=b"short", headers=lead)
    assert wrong.status_code == 422


def test_upload_rules(client, lead, rider):
    assert (
        client.post(
            "/api/lms/uploads",
            json={"filename": "a.zip", "size": 10, "purpose": "package"},
            headers=rider,
        ).status_code
        == 403
    )
    assert (
        client.post(
            "/api/lms/uploads",
            json={"filename": "a.exe", "size": 10, "purpose": "package"},
            headers=lead,
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/lms/uploads",
            json={"filename": "a.mp4", "size": 10**12, "purpose": "video"},
            headers=lead,
        ).status_code
        == 422
    )


FAKE_MP4 = b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isom" + bytes(range(256)) * 40


def test_video_steps_play_with_range_requests_and_complete(client, lead, rider, monkeypatch):
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "upload_chunk_bytes", 4096)
    uid = rider_id(client, lead)
    course = make_course(client, lead, "Watch and learn")
    r = send_in_pieces(client, lead, FAKE_MP4, "intro.mp4", "video", course["id"])
    assert r.status_code == 201, r.text
    item = r.json()["items"][0]
    assert item["kind"] == "video"
    publish(client, lead, course["id"])
    client.post(f"/api/lms/courses/{course['id']}/enrol", json={"user_ids": [uid]}, headers=lead)
    launch = client.post(f"/api/learn/items/{item['id']}/launch", headers=rider).json()
    assert launch["standard"] == "video" and launch["url"].startswith("/api/lms/media/")
    whole = client.get(launch["url"])
    assert whole.status_code == 200 and whole.content == FAKE_MP4
    part = client.get(launch["url"], headers={"Range": "bytes=100-199"})
    assert part.status_code == 206 and part.content == FAKE_MP4[100:200]
    assert part.headers["content-range"] == f"bytes 100-199/{len(FAKE_MP4)}"
    tail = client.get(launch["url"], headers={"Range": "bytes=-50"})
    assert tail.status_code == 206 and tail.content == FAKE_MP4[-50:]
    assert client.get(launch["url"], headers={"Range": "bytes=999999-"}).status_code == 416
    assert client.get("/api/lms/media/not-a-token").status_code in {401, 403}
    done = client.post(f"/api/learn/items/{item['id']}/complete", headers=rider)
    assert done.status_code == 200 and done.json()["status"] == "completed"
    not_video = client.post(
        "/api/lms/uploads", json={"filename": "n.mp4", "size": 20, "purpose": "video"}, headers=lead
    ).json()
    client.put(f"/api/lms/uploads/{not_video['id']}/chunks/0", content=b"x" * 20, headers=lead)
    bad = client.post(
        f"/api/lms/uploads/{not_video['id']}/finish", json={"course_id": course["id"]}, headers=lead
    )
    assert bad.status_code == 422


def test_a_package_with_several_launch_points_becomes_several_steps(client, lead, rider):
    uid = rider_id(client, lead)
    course = make_course(client, lead, "Two lessons in one package")
    r = client.post(
        f"/api/lms/courses/{course['id']}/packages",
        files={"file": ("multi.zip", samples.scorm12_multi(), "application/zip")},
        data={"minutes": "20"},
        headers=lead,
    )
    assert r.status_code == 201, r.text
    items = r.json()["items"]
    assert [i["title"] for i in items] == ["Lesson 1: before you start", "Lesson 2: on the floor"]
    publish(client, lead, course["id"])
    client.post(f"/api/lms/courses/{course['id']}/enrol", json={"user_ids": [uid]}, headers=lead)
    urls = [
        client.post(f"/api/learn/items/{i['id']}/launch", headers=rider).json()["url"]
        for i in items
    ]
    assert "lesson1.html" in urls[0] and "lesson2.html" in urls[1]
    page = client.get(urls[1])
    assert page.status_code == 200 and "API" in page.text


# --------------------------------------------------------------------------- email and reminders


def set_email(username: str, home: str, email: str | None) -> None:
    with SessionLocal() as db:
        u = db.scalar(select(User).where(User.username == username, User.tenant_id == home))
        u.email = email
        db.commit()


def test_reminders_go_out_once_and_manager_gets_a_digest(client, lead, rider):
    uid = rider_id(client, lead)
    set_email("arjun.rider", "logistics", "arjun@logistics.example.invalid")
    set_email("manoj.lnd", "logistics", "manoj@logistics.example.invalid")
    soon = simple_course(client, lead, "Due soon course")
    late = simple_course(client, lead, "Late course")
    for c in (soon, late):
        publish(client, lead, c["id"])
        client.post(f"/api/lms/courses/{c['id']}/enrol", json={"user_ids": [uid]}, headers=lead)
    with SessionLocal() as db:
        for cid, days in ((soon["id"], 2), (late["id"], -5)):
            e = db.scalar(
                select(LmsEnrolment).where(
                    LmsEnrolment.course_id == cid, LmsEnrolment.user_id == uid
                )
            )
            e.due_at = utcnow() + timedelta(days=days)
        db.commit()
    first = client.post("/api/lms/notifications/run", json={"digest": True}, headers=lead).json()
    assert first["due_soon"] >= 1 and first["overdue"] >= 1 and first["digest"] == 1
    assert first["recorded"] >= 3  # the demonstration backend keeps them in the outbox
    again = client.post("/api/lms/notifications/run", json={}, headers=lead).json()
    assert again["due_soon"] == 0 and again["overdue"] == 0
    box = client.get("/api/lms/notifications", headers=lead).json()["messages"]
    subjects = [m["subject"] for m in box]
    assert any("Due" in s and "Due soon course" in s for s in subjects)
    assert any(s.startswith("Overdue: Late course") for s in subjects)
    assert any(s.startswith("Weekly learning summary") for s in subjects)
    assert all(m["status"] == "recorded" for m in box)
    assert client.get("/api/lms/notifications", headers=rider).status_code == 403


def test_reminders_respect_organisation_settings(client, lead):
    r = client.put(
        "/api/lms/settings/reminders",
        json={
            "enabled": False,
            "due_soon_days": 3,
            "overdue_every_days": 3,
            "expiry_days": 30,
            "digest": True,
            "digest_weekday": 0,
        },
        headers=lead,
    )
    assert r.status_code == 200 and r.json()["enabled"] is False
    counts = client.post("/api/lms/notifications/run", json={"digest": True}, headers=lead).json()
    assert counts["due_soon"] == counts["overdue"] == counts["digest"] == 0
    client.put(
        "/api/lms/settings/reminders",
        json={
            "enabled": True,
            "due_soon_days": 3,
            "overdue_every_days": 3,
            "expiry_days": 30,
            "digest": True,
            "digest_weekday": 0,
        },
        headers=lead,
    )
    assert (
        client.put(
            "/api/lms/settings/reminders", json={"due_soon_days": 0}, headers=lead
        ).status_code
        == 422
    )


def test_nudge_is_limited_to_one_a_day(client, lead):
    set_email("arjun.rider", "logistics", "arjun@logistics.example.invalid")
    uid = rider_id(client, lead)
    course = simple_course(client, lead, "Nudge me")
    publish(client, lead, course["id"])
    client.post(f"/api/lms/courses/{course['id']}/enrol", json={"user_ids": [uid]}, headers=lead)
    with SessionLocal() as db:
        eid = db.scalar(
            select(LmsEnrolment.id).where(
                LmsEnrolment.course_id == course["id"], LmsEnrolment.user_id == uid
            )
        )
    assert client.post(f"/api/lms/enrolments/{eid}/nudge", headers=lead).status_code == 200
    assert client.post(f"/api/lms/enrolments/{eid}/nudge", headers=lead).status_code == 409


def test_job_endpoint_needs_the_secret_unless_demo(client, monkeypatch):
    from app.core.config import get_settings

    s = get_settings()
    assert client.post("/api/jobs/run").status_code == 403
    monkeypatch.setattr(s, "demo_login", True)
    assert client.post("/api/jobs/run").status_code == 200
    assert client.get("/api/jobs/run").status_code == 200  # Vercel Cron calls with GET
    monkeypatch.setattr(s, "demo_login", False)
    monkeypatch.setattr(s, "cron_secret", "s" * 20)
    assert (
        client.post("/api/jobs/run", headers={"Authorization": "Bearer wrong"}).status_code == 403
    )
    ok = client.post("/api/jobs/run", headers={"Authorization": "Bearer " + "s" * 20})
    assert ok.status_code == 200 and "organisations" in ok.json()


def test_smtp_failures_are_recorded_and_can_be_retried(client, lead, monkeypatch):
    from app.core.config import get_settings
    from app.services import mail

    s = get_settings()
    monkeypatch.setattr(s, "mail_backend", "smtp")
    monkeypatch.setattr(s, "smtp_host", "smtp.invalid")

    def boom(row):
        raise OSError("no route")

    monkeypatch.setattr(mail, "_send_smtp", boom)
    with SessionLocal() as db:
        mail.queue(
            db,
            tenant_id="logistics",
            user_id=None,
            kind="nudge",
            to="x@y.example",
            subject="Hi",
            text="Hi",
            dedupe=f"t:{time.time()}",
        )
        out = mail.deliver(db)
        db.commit()
    assert out["failed"] >= 1
    monkeypatch.setattr(mail, "_send_smtp", lambda row: None)
    retried = client.post("/api/lms/notifications/retry", headers=lead).json()
    assert retried["retried"] >= 1 and retried["sent"] >= 1


# --------------------------------------------------------------------------- certificates and renewal


def test_certificates_expire_and_renewal_keeps_the_old_one(client, lead, rider):
    uid = rider_id(client, lead)
    course = simple_course(client, lead, "Annual refresher", valid_months=0)
    cid = course["id"]
    client.patch(f"/api/lms/courses/{cid}", json={"valid_months": 12}, headers=lead)
    publish(client, lead, cid)
    client.post(f"/api/lms/courses/{cid}/enrol", json={"user_ids": [uid]}, headers=lead)
    finish(client, rider, cid)
    row = next(
        c
        for c in client.get("/api/learn/courses", headers=rider).json()["completed"]
        if c["id"] == cid
    )
    assert row["certificate_state"] == "valid" and row["certificate_expires_at"]
    code = client.get(f"/api/learn/certificates/{row['certificate_id']}", headers=rider).json()[
        "verify_code"
    ]
    assert client.get(f"/api/lms/verify/{code}").json()["valid"] is True
    # too early to renew
    assert client.post(f"/api/learn/courses/{cid}/renew", headers=rider).status_code == 409
    # time passes: the certificate is about to run out
    with SessionLocal() as db:
        cert = db.scalar(select(LmsCertificate).where(LmsCertificate.verify_code == code))
        cert.expires_at = utcnow() + timedelta(days=10)
        db.commit()
    due = client.get("/api/lms/reports/certificates", headers=lead).json()["certificates"]
    assert any(d["course"] == "Annual refresher" and d["state"] == "expiring" for d in due)
    counts = client.post("/api/lms/notifications/run", json={}, headers=lead).json()
    assert counts["renewals"] >= 1  # the next round starts by itself
    now = next(
        c
        for c in client.get("/api/learn/courses", headers=rider).json()["assigned"]
        if c["id"] == cid
    )
    assert now["status"] == "not_started" and now["due_at"]
    finish(client, rider, cid)
    certs = [
        c
        for c in client.get("/api/learn/certificates", headers=rider).json()
        if c["course_title"] == "Annual refresher"
    ]
    assert len(certs) == 2  # the first stays on record
    # a lapsed certificate says so on the public check page
    with SessionLocal() as db:
        cert = db.scalar(select(LmsCertificate).where(LmsCertificate.verify_code == code))
        cert.expires_at = utcnow() - timedelta(days=1)
        db.commit()
    check = client.get(f"/api/lms/verify/{code}").json()
    assert check["valid"] is False and check["state"] == "expired"


def test_manager_can_renew_a_finished_course(client, lead, rider):
    uid = rider_id(client, lead)
    course = simple_course(client, lead, "Renew by hand")
    publish(client, lead, course["id"])
    client.post(f"/api/lms/courses/{course['id']}/enrol", json={"user_ids": [uid]}, headers=lead)
    with SessionLocal() as db:
        eid = db.scalar(
            select(LmsEnrolment.id).where(
                LmsEnrolment.course_id == course["id"], LmsEnrolment.user_id == uid
            )
        )
    assert client.post(f"/api/lms/enrolments/{eid}/renew", headers=lead).status_code == 409
    finish(client, rider, course["id"])
    r = client.post(f"/api/lms/enrolments/{eid}/renew", headers=lead)
    assert r.status_code == 200 and r.json() == {"status": "not_started", "cycle": 2}


# --------------------------------------------------------------------------- reports


def test_question_analysis_and_who_is_stuck(client, lead, rider):
    uid = rider_id(client, lead)
    course = make_course(client, lead, "Quiz analysis", pass_mark=50)
    quiz = add(client, lead, course["id"], "quiz", "Check", QUIZ)
    publish(client, lead, course["id"])
    client.post(f"/api/lms/courses/{course['id']}/enrol", json={"user_ids": [uid]}, headers=lead)
    step = quiz["items"][0]["id"]
    for _ in range(2):  # two wrong tries
        r = client.post(
            f"/api/learn/items/{step}/submit",
            json={"answers": {"q1": ["b"], "q2": ["c"]}},
            headers=rider,
        )
        assert r.status_code == 200 and r.json()["passed"] is False
    r = client.get(f"/api/lms/reports/courses/{course['id']}", headers=lead).json()
    q1 = next(q for q in r["questions"] if q["id"] == "q1")
    assert q1["answered"] == 1 and q1["correct_rate"] == 0 and q1["first_try_rate"] == 0
    assert q1["top_wrong"] == "Any" and q1["top_wrong_pct"] == 100
    assert {o["id"] for o in q1["options"] if o["correct"]} == {"a"}
    only = client.get(f"/api/lms/reports/courses/{course['id']}/questions", headers=lead).json()
    assert len(only["questions"]) == 2
    stuck = client.get("/api/lms/reports/stuck", headers=lead).json()
    mine = next(p for p in stuck["people"] if p["course"] == "Quiz analysis")
    assert mine["reason"] == "quiz_failed" and "2 times" in mine["detail"]
    assert stuck["counts"]["quiz_failed"] >= 1
    assert client.get("/api/lms/reports/stuck", headers=rider).status_code == 403


def test_idle_learners_are_flagged(client, lead):
    uid = rider_id(client, lead)
    course = simple_course(client, lead, "Gone quiet")
    publish(client, lead, course["id"])
    client.post(f"/api/lms/courses/{course['id']}/enrol", json={"user_ids": [uid]}, headers=lead)
    with SessionLocal() as db:
        e = db.scalar(
            select(LmsEnrolment).where(
                LmsEnrolment.course_id == course["id"], LmsEnrolment.user_id == uid
            )
        )
        e.status, e.progress = "in_progress", 40
        e.last_activity_at = utcnow() - timedelta(days=15)
        db.commit()
    people_ = client.get("/api/lms/reports/stuck", headers=lead).json()["people"]
    row = next(p for p in people_ if p["course"] == "Gone quiet")
    assert row["reason"] == "stalled" and row["idle_days"] >= 15


# --------------------------------------------------------------------------- people import


CSV = (
    "name,email,work_role,groups,role\n"
    "Isha Menon,isha.menon@logistics.example.invalid,rider,Depot A;Early,worker\n"
    "Joel Dsouza,joel.dsouza@logistics.example.invalid,rider,Depot A,worker\n"
    "Kiran Rao,not-an-email,rider,,worker\n"
    "Lata Shah,lata@logistics.example.invalid,rider,,wizard\n"
)


@pytest.fixture(scope="module")
def admin(client) -> dict[str, str]:
    return login(client, "pradeep.ops", "logistics")


def test_import_previews_then_creates_people_and_groups(client, lead, rider):
    admin = login(client, client_admin_username(client), "logistics")
    files = {"file": ("people.csv", CSV, "text/csv")}
    preview = client.post(
        "/api/lms/people/import", files=files, data={"dry_run": "true"}, headers=admin
    )
    assert preview.status_code == 200, preview.text
    body = preview.json()
    assert body["summary"] == {"create": 2, "update": 0, "error": 2}
    bad = [r for r in body["rows"] if r["action"] == "error"]
    assert "email is not valid" in bad[0]["problems"][0] and "role" in bad[1]["problems"][0]
    # nothing was created by the preview
    assert not any(p["name"] == "Isha Menon" for p in people(client, lead))
    # applying with errors is refused
    refused = client.post(
        "/api/lms/people/import",
        files={"file": ("p.csv", CSV, "text/csv")},
        data={"dry_run": "false"},
        headers=admin,
    )
    assert refused.status_code == 422
    good = "\n".join(CSV.splitlines()[:3])
    ok = client.post(
        "/api/lms/people/import",
        files={"file": ("p.csv", good, "text/csv")},
        data={"dry_run": "false"},
        headers=admin,
    )
    assert ok.status_code == 200, ok.text
    created = ok.json()["created"]
    assert [c["name"] for c in created] == ["Isha Menon", "Joel Dsouza"]
    # a temporary password works once, and people landed in the named groups
    pw = created[0]["password"]
    signin = client.post(
        "/api/auth/login",
        json={"username": created[0]["username"], "password": pw, "tenant_id": "logistics"},
    )
    assert signin.status_code == 200
    groups = {g["name"]: g["members"] for g in client.get("/api/lms/groups", headers=lead).json()}
    assert groups["Depot A"] == 2 and groups["Early"] == 1
    # running it again updates instead of duplicating
    again = client.post(
        "/api/lms/people/import",
        files={"file": ("p.csv", good, "text/csv")},
        data={"dry_run": "true"},
        headers=admin,
    ).json()
    assert again["summary"]["create"] == 0 and again["summary"]["update"] == 2
    assert client.get("/api/lms/people/template.csv", headers=admin).text.startswith("name,email")
    assert (
        client.post(
            "/api/lms/people/import", files={"file": ("p.csv", good, "text/csv")}, headers=rider
        ).status_code
        == 403
    )


def client_admin_username(client) -> str:
    with SessionLocal() as db:
        for cand in db.scalars(select(User).where(User.tenant_id == "logistics")):
            if "client_admin" in cand.roles:
                return cand.username
    raise AssertionError("no client admin in the seed")


def test_import_reads_semicolon_files_and_rejects_bad_headers(client):
    admin = login(client, client_admin_username(client), "logistics")
    semi = "name;email;role\nMeera Das;meera.das@logistics.example.invalid;worker\n"
    r = client.post(
        "/api/lms/people/import",
        files={"file": ("s.csv", semi, "text/csv")},
        data={"dry_run": "true"},
        headers=admin,
    )
    assert r.status_code == 200 and r.json()["summary"]["create"] == 1
    nameless = client.post(
        "/api/lms/people/import",
        files={"file": ("s.csv", "email\na@b.co\n", "text/csv")},
        headers=admin,
    )
    assert nameless.status_code == 422


# --------------------------------------------------------------------------- branding


def test_brand_colour_must_work_with_white_text(client, lead, rider):
    assert (
        client.put("/api/lms/settings/brand", json={"colour": "#ffee00"}, headers=lead).status_code
        == 422
    )
    assert (
        client.put("/api/lms/settings/brand", json={"colour": "blue"}, headers=lead).status_code
        == 422
    )
    ok = client.put("/api/lms/settings/brand", json={"colour": "#124a8c"}, headers=lead)
    assert ok.status_code == 200 and ok.json()["colour"] == "#124a8c"
    me = client.get("/api/auth/me", headers=rider).json()
    assert me["brand"]["colour"] == "#124a8c"
    assert (
        client.put("/api/lms/settings/brand", json={"colour": "#124a8c"}, headers=rider).status_code
        == 403
    )


PNG = base64.b64encode(
    bytes.fromhex(
        "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4890000000d49444154789c6360f8cfc0f01f0005000101a5f645400000000049454e44ae426082"
    )
).decode()


def test_logo_must_be_a_small_image(client, lead, rider):
    ok = client.put(
        "/api/lms/settings/brand", json={"logo": f"data:image/png;base64,{PNG}"}, headers=lead
    )
    assert ok.status_code == 200 and ok.json()["logo"].startswith("data:image/png")
    assert (
        client.get("/api/auth/me", headers=rider)
        .json()["brand"]["logo"]
        .startswith("data:image/png")
    )
    assert (
        client.put(
            "/api/lms/settings/brand",
            json={"logo": "data:image/svg+xml;base64,PHN2Zz48L3N2Zz4="},
            headers=lead,
        ).status_code
        == 422
    )
    big = base64.b64encode(b"\x00" * (250 * 1024)).decode()
    assert (
        client.put(
            "/api/lms/settings/brand", json={"logo": f"data:image/png;base64,{big}"}, headers=lead
        ).status_code
        == 422
    )
    assert (
        client.put("/api/lms/settings/brand", json={"logo": ""}, headers=lead).json()["logo"]
        is None
    )


# --------------------------------------------------------------------------- single sign-on

ISSUER = "https://idp.example.test"


class FakeIdp:
    """Stands in for the organisation's identity provider."""

    def __init__(self):
        self.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        pub = jwt.algorithms.RSAAlgorithm.to_jwk(self.key.public_key(), as_dict=True)
        pub.update({"kid": "k1", "alg": "RS256", "use": "sig"})
        self.jwks = {"keys": [pub]}
        self.claims: dict = {}
        self.nonce = ""
        self.seen_form: dict = {}

    def doc(self) -> dict:
        return {
            "issuer": ISSUER,
            "authorization_endpoint": f"{ISSUER}/authorize",
            "token_endpoint": f"{ISSUER}/token",
            "jwks_uri": f"{ISSUER}/jwks",
        }

    def id_token(self, **over) -> str:
        now = int(time.time())
        claims = {
            "iss": ISSUER,
            "sub": "u-123",
            "aud": "client-abc",
            "iat": now,
            "exp": now + 300,
            "email": "sso.person@logistics.example.invalid",
            "email_verified": True,
            "name": "Sso Person",
            "nonce": self.nonce,
            **self.claims,
            **over,
        }
        return jwt.encode(claims, self.key, algorithm="RS256", headers={"kid": "k1"})


@pytest.fixture()
def idp(monkeypatch) -> FakeIdp:
    fake = FakeIdp()
    sso._discovery_cache.clear()

    def get_json(url):
        return fake.doc() if url.endswith("openid-configuration") else fake.jwks

    def post_form(url, data):
        fake.seen_form = data
        return {"id_token": fake.id_token()}

    monkeypatch.setattr(sso, "get_json", get_json)
    monkeypatch.setattr(sso, "post_form", post_form)
    return fake


def configure(client, headers, **over) -> dict:
    body = {
        "enabled": True,
        "issuer": ISSUER,
        "client_id": "client-abc",
        "client_secret": "s3cret",
        "email_domains": ["logistics.example.invalid"],
        "default_role": "worker",
        "default_work_role": "rider",
        "auto_provision": True,
        **over,
    }
    return client.put("/api/sso", json=body, headers=headers)


def run_flow(client, idp, org="logistics"):
    start = client.get(f"/api/auth/sso/{org}/start", follow_redirects=False)
    assert start.status_code == 303, start.text
    from urllib.parse import parse_qs, urlparse

    q = parse_qs(urlparse(start.headers["location"]).query)
    idp.nonce = q["nonce"][0]
    assert q["code_challenge_method"] == ["S256"] and q["client_id"] == ["client-abc"]
    return client.get(
        "/api/auth/sso/callback",
        params={"code": "abc", "state": q["state"][0]},
        follow_redirects=False,
    ), q


def test_sso_signs_people_in_and_creates_them_the_first_time(client, idp):
    admin = login(client, client_admin_username(client), "logistics")
    assert client.get("/api/auth/sso/logistics/status").json()["enabled"] is False
    saved = configure(client, admin)
    assert saved.status_code == 200, saved.text
    body = saved.json()
    assert body["has_secret"] is True and "client_secret" not in body and "s3cret" not in saved.text
    assert body["redirect_uri"].endswith("/api/auth/sso/callback")
    assert client.get("/api/auth/sso/logistics/status").json()["enabled"] is True
    resp, q = run_flow(client, idp)
    assert resp.status_code == 303 and resp.headers["location"].startswith("/sso/complete#token=")
    token = resp.headers["location"].split("token=")[1]
    me = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"}).json()
    assert (
        me["display_name"] == "Sso Person"
        and me["roles"] == ["worker"]
        and me["work_role"] == "rider"
    )
    assert idp.seen_form["client_secret"] == "s3cret" and idp.seen_form["code_verifier"]
    # second time: the same person, not a new one
    resp2, _ = run_flow(client, idp)
    me2 = client.get(
        "/api/auth/me",
        headers={"Authorization": "Bearer " + resp2.headers["location"].split("token=")[1]},
    ).json()
    assert me2["user_id"] == me["user_id"]


def test_redirect_address_prefers_the_configured_public_url(client, monkeypatch):
    from app.core.config import get_settings

    admin = login(client, client_admin_username(client), "logistics")
    seen = client.get("/api/sso", headers=admin).json()["redirect_uri"]
    assert seen.endswith("/api/auth/sso/callback")
    monkeypatch.setattr(get_settings(), "public_url", "https://learn.example.test/")
    assert (
        client.get("/api/sso", headers=admin).json()["redirect_uri"]
        == "https://learn.example.test/api/auth/sso/callback"
    )


def test_sso_refuses_the_wrong_person(client, idp):
    admin = login(client, client_admin_username(client), "logistics")
    configure(client, admin)
    idp.claims = {"email": "someone@other.example.invalid"}
    resp, _ = run_flow(client, idp)
    assert resp.headers["location"].startswith("/signin?sso_error=")
    assert "cannot%20sign%20in" in resp.headers["location"]
    idp.claims = {"email_verified": False}
    resp, _ = run_flow(client, idp)
    assert "verified" in resp.headers["location"]
    # a token from the wrong audience or with the wrong nonce does not pass
    idp.claims = {"aud": "someone-else"}
    resp, _ = run_flow(client, idp)
    assert "could%20not%20be%20verified" in resp.headers["location"]
    idp.claims = {}
    start = client.get("/api/auth/sso/logistics/start", follow_redirects=False)
    from urllib.parse import parse_qs, urlparse

    state = parse_qs(urlparse(start.headers["location"]).query)["state"][0]
    idp.nonce = "not-the-nonce"
    resp = client.get(
        "/api/auth/sso/callback", params={"code": "x", "state": state}, follow_redirects=False
    )
    assert "could%20not%20be%20verified" in resp.headers["location"]
    bad = client.get(
        "/api/auth/sso/callback", params={"code": "x", "state": "garbage"}, follow_redirects=False
    )
    assert bad.headers["location"].startswith("/signin?sso_error=")


def test_sso_can_require_people_to_be_added_first(client, idp):
    admin = login(client, client_admin_username(client), "logistics")
    configure(client, admin, auto_provision=False)
    idp.claims = {"email": "new.face@logistics.example.invalid", "sub": "u-999"}
    resp, _ = run_flow(client, idp)
    assert "not%20been%20added" in resp.headers["location"]
    # an existing person with that email is matched and linked
    set_email("arjun.rider", "logistics", "new.face@logistics.example.invalid")
    resp, _ = run_flow(client, idp)
    assert resp.headers["location"].startswith("/sso/complete#token=")


def test_sso_settings_are_checked_and_private(client, idp, rider):
    admin = login(client, client_admin_username(client), "logistics")
    assert configure(client, rider).status_code == 403
    assert configure(client, admin, issuer="http://idp.example.com").status_code == 422
    assert configure(client, admin, client_id="").status_code == 422
    assert configure(client, admin, default_role="admin").status_code == 422
    assert configure(client, admin, default_work_role=None).status_code == 422
    ok = configure(client, admin, client_secret=None)  # blank keeps the saved secret
    assert ok.json()["has_secret"] is True
    test = client.post("/api/sso/test", json={"issuer": ISSUER}, headers=admin)
    assert test.json()["ok"] is True
    off = configure(client, admin, enabled=False)
    assert off.json()["enabled"] is False
    assert client.get("/api/auth/sso/logistics/start", follow_redirects=False).status_code == 404


def test_secrets_are_sealed_not_stored_plain(client, idp):
    admin = login(client, client_admin_username(client), "logistics")
    configure(client, admin, client_secret="topsecret-value")
    from app.models import SsoConnection

    with SessionLocal() as db:
        c = db.get(SsoConnection, "logistics")
        assert "topsecret-value" not in c.client_secret_enc
        assert sso.unseal(c.client_secret_enc) == "topsecret-value"


# --------------------------------------------------------------------------- additive schema


def test_schema_sync_adds_missing_columns_without_data_loss(tmp_path):
    from sqlalchemy import create_engine, inspect, text

    from app.core import schema_sync

    eng = create_engine(f"sqlite:///{tmp_path}/old.db")
    with eng.begin() as c:
        c.execute(
            text(
                "CREATE TABLE users (id VARCHAR(36) PRIMARY KEY, tenant_id VARCHAR(64), "
                "username VARCHAR(64), display_name VARCHAR(128), password_hash VARCHAR(128), "
                "roles JSON, work_role VARCHAR(64), active BOOLEAN, created_at DATETIME)"
            )
        )
        c.execute(text("INSERT INTO users VALUES ('1','t','u','U','h','[]',NULL,1,'2026-01-01')"))
        c.execute(
            text("CREATE TABLE organisations (key VARCHAR(64) PRIMARY KEY, name VARCHAR(200))")
        )
        c.execute(text("INSERT INTO organisations VALUES ('k','K')"))
    changes = schema_sync.sync(eng)
    assert "users.email" in changes and "organisations.settings" in changes
    cols = {c["name"] for c in inspect(eng).get_columns("users")}
    assert {"email", "external_id"} <= cols
    with eng.connect() as c:
        assert c.execute(text("SELECT username FROM users")).scalar() == "u"
        assert c.execute(text("SELECT settings FROM organisations")).scalar() == "{}"
    assert schema_sync.sync(eng) == []


def test_client_admin_can_list_packages_but_not_export_them(client):
    admin = login(client, client_admin_username(client), "logistics")
    assert client.get("/api/packages", headers=admin).status_code == 200
    assert client.post("/api/packages", headers=admin).status_code == 403
