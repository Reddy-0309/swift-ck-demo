"""P6.7: what a phone may keep, for how long, and what it reports when it is back."""

from __future__ import annotations

import uuid
from datetime import timedelta
from typing import Any

from sqlalchemy import select

from app.core.db import session_scope, worker_engine
from app.core.security import utcnow
from app.models import KnowledgeEvent, OfflinePhone
from app.services import field
from tests.conftest import Client, make_org, make_user
from tests.integration.test_impact import execute
from tests.integration.test_privacy import consented, new_admin
from tests.school import School, lesson
from tests.team import audit_of, code, ok


def sync(who: Client, *held: str, language: str = "en") -> dict[str, Any]:
    out: dict[str, Any] = ok(
        who("POST", "/api/field/sync", json={"language": language, "held": list(held)})
    )
    return out


def fetch(who: Client, *keys: str, language: str = "en") -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = ok(
        who("POST", "/api/field/guides", json={"language": language, "keys": list(keys)})
    )
    return out


def finish(who: Client, *held: str, events: list[dict[str, Any]] | None = None) -> list[str]:
    body = {"held": list(held), "events": events or []}
    out: list[str] = ok(who("POST", "/api/field/finish", json=body))["refused"]
    return out


def opened(v: dict[str, Any], **more: Any) -> dict[str, Any]:
    return {
        "id": str(uuid.uuid4()), "kind": "guide", "seconds_ago": 3600, "version_id": v["id"],
        "language": "en", **more,
    }  # fmt: skip


def views(org: str) -> list[KnowledgeEvent]:
    with session_scope(org) as db:
        rows = db.scalars(select(KnowledgeEvent).where(KnowledgeEvent.channel == "offline")).all()
        db.expunge_all()
        return list(rows)


def test_a_phone_may_keep_what_its_owner_may_read_and_for_how_long(school: School) -> None:
    v = school.publish()
    worker = school.learner()
    plan = sync(worker)
    [guide] = plan["guides"]
    assert guide["version_id"] == v["id"]
    assert guide["hours"] == {"HIGH": 72, "MEDIUM": 168, "LOW": 336}[v["risk"]]
    [text] = fetch(worker, guide["key"])
    online = school.read(guide["key"], worker)
    assert text["answer"]["content"] == online["content"]
    assert text["answer"]["media_refs"] == []
    assert text["stamp"] == guide["stamp"]


def test_a_withdrawn_guide_is_off_the_list_before_anything_new_is_sent(school: School) -> None:
    v = school.publish()
    worker = school.learner()
    key = sync(worker)["guides"][0]["key"]
    fetch(worker, key)
    ok(school.post(school.sme, v, "withdraw", reason="Wrong pressure"))
    # The phone has not connected since, so its owner is on the list of people to call.
    reach = ok(school.sme("GET", f"/api/versions/{v['id']}/reach"))
    assert [p["name"] for p in reach["phones"]] == ["Test Person"]
    assert sync(worker, v["id"])["guides"] == []
    assert fetch(worker, key) == []
    # Still counted until the phone says that the text is gone.
    assert len(ok(school.sme("GET", f"/api/versions/{v['id']}/reach"))["phones"]) == 1
    finish(worker)
    assert ok(school.sme("GET", f"/api/versions/{v['id']}/reach"))["phones"] == []
    [first, *_] = audit_of(school.org, "guide.readers_listed")
    assert first == {"readers": 0, "phones": 1}


def test_guides_for_certain_roles_never_leave_the_service(school: School) -> None:
    v = school.edited(school.draft(), lambda b: b.update(audience=["Boiler operator"]))
    v = school.publish(v)
    operator = school.reader("Boiler operator", "worker")
    key = ok(operator("GET", "/api/knowledge/guides?language=en"))[0]["key"]
    plan = sync(operator)
    assert (plan["guides"], plan["restricted"]) == ([], 1)
    assert fetch(operator, key) == []
    # Somebody without the role does not even learn that there is one.
    assert sync(school.learner())["restricted"] == 0


def test_another_language_is_never_chosen(school: School) -> None:
    v = school.publish()
    worker = school.learner()
    plan = sync(worker, language="hi")
    assert (plan["guides"], plan["other_language"]) == ([], 1)
    school.approve_translation(school.translate(v))
    [guide] = sync(worker, language="hi")["guides"]
    [text] = fetch(worker, guide["key"], language="hi")
    assert text["answer"]["title"] == guide["title"] != v["title"]
    assert code(worker("POST", "/api/field/sync", json={"language": "xx", "held": []}))[0] == 422


def test_reading_offline_counts_once_and_by_its_age(school: School) -> None:
    v = school.publish()
    worker = school.learner()
    sync(worker)
    event = opened(v)
    finish(worker, v["id"], events=[event])
    finish(worker, v["id"], events=[event, opened(v, seconds_ago=10**9)])
    rows = sorted(views(school.org), key=lambda e: e.at)
    assert [(e.object_version, e.outcome) for e in rows] == [(1, "answer")] * 2
    assert timedelta(minutes=59) < utcnow() - rows[1].at < timedelta(minutes=61)
    assert utcnow() - rows[0].at < timedelta(days=31)
    [reader] = ok(school.sme("GET", f"/api/versions/{v['id']}/reach"))["readers"]
    assert (reader["name"], reader["times"]) == ("Test Person", 2)


def test_nothing_is_recorded_about_a_child(school: School) -> None:
    v = school.publish()
    child, _ = consented(school, new_admin(school))
    finish(child, v["id"], events=[opened(v)])
    assert views(school.org) == []


def test_lessons_up_to_the_next_quiz_can_be_read_and_finished(school: School) -> None:
    quiz = {
        "title": "Visit",
        "body": {"kind": "link", "url": "https://example.com", "note": ""},
    }
    course = school.live(lesson("One"), lesson("Two"), quiz, lesson("Four"), ordered=True)
    worker = school.learner()
    assert sync(worker)["lessons"] == []
    school.enrol(course, worker)
    lessons = sync(worker)["lessons"]
    assert [(x["title"], x["done"], x["hours"]) for x in lessons] == [
        ("One", False, 336),
        ("Two", False, 336),
    ]
    refs = [{"course_id": x["course_id"], "step_id": x["step_id"]} for x in lessons]
    texts = ok(worker("POST", "/api/field/lessons", json={"steps": refs}))
    assert len(texts) == 2
    assert texts[0]["parts"]
    assert all(p["image"] is None for t in texts for p in t["parts"])
    done = [{"id": str(uuid.uuid4()), "kind": "lesson", "seconds_ago": 60, **r} for r in refs]
    # Out of order: the second waits for the first, so it is refused and can be sent again.
    assert finish(worker, events=[done[1]]) == [done[1]["id"]]
    assert finish(worker, events=done) == []
    assert finish(worker, events=done) == []
    assert [s["status"] for s in school.seen(worker, course)["content"]][:3] == [
        "done",
        "done",
        "open",
    ]
    link = school.seen(worker, course)["content"][2]["id"]
    sly = {"id": str(uuid.uuid4()), "kind": "lesson", "seconds_ago": 1, **refs[0], "step_id": link}
    assert finish(worker, events=[sly]) == [sly["id"]]


def test_the_service_remembers_a_copy_that_the_browser_deleted(school: School) -> None:
    worker = school.learner()
    assert ok(worker("GET", "/api/field/copy"))["synced_at"] is None
    sync(worker)
    assert ok(worker("GET", "/api/field/copy"))["synced_at"]
    ok(worker("DELETE", "/api/field/copy"), 204)
    assert ok(worker("GET", "/api/field/copy"))["synced_at"] is None
    sync(worker)
    ok(worker("POST", "/api/auth/logout"), 204)
    with session_scope(school.org) as db:
        assert db.scalars(select(OfflinePhone)).all() == []


def test_one_person_cannot_touch_the_phone_or_the_history_of_another(school: School) -> None:
    v = school.publish()
    one, two = school.learner(), school.learner()
    fetch_key = sync(one)["guides"][0]["key"]
    fetch(one, fetch_key)
    sync(two)
    finish(two)
    ok(two("DELETE", "/api/field/copy"), 204)
    assert len(ok(school.sme("GET", f"/api/versions/{v['id']}/reach"))["phones"]) == 1
    event = opened(v)
    finish(two, events=[event])
    finish(one, v["id"], events=[event])
    assert len(views(school.org)) == 2


def test_another_client_sees_nothing(school: School) -> None:
    v = school.publish()
    worker = school.learner()
    fetch(worker, sync(worker)["guides"][0]["key"])
    other = make_org()
    stranger = school.client()
    assert stranger.sign_in(make_user(other, "sme")).status_code == 200
    assert code(stranger("GET", f"/api/versions/{v['id']}/reach"))[0] == 404
    assert sync(stranger, v["id"])["guides"] == []
    finish(stranger, events=[opened(v)])
    assert views(other) == []
    assert code(worker("GET", f"/api/versions/{v['id']}/reach")) == (403, "missing_capability")


def test_a_phone_that_never_came_back_is_forgotten(school: School) -> None:
    worker = school.learner()
    sync(worker)
    execute("UPDATE core.offline_phones SET synced_at = now() - interval '91 days'")
    sync(school.learner())
    with session_scope(school.org, worker_engine()) as db:
        field.forget_old(db)
    with session_scope(school.org) as db:
        assert len(db.scalars(select(OfflinePhone)).all()) == 1
