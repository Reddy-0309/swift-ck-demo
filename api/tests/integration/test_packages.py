"""P4.2 and P4.3: the content gateway, what packages can reach, and what they may report."""

from __future__ import annotations

import uuid
from datetime import timedelta

import httpx
import pytest

from app.core.db import session_scope
from app.models import LaunchSession, PackageState
from app.services.learn import tracking
from tests.school import Opened, School, cmi5, gateway, scorm, tincan
from tests.team import code, ok

DONE = {"cmi.core.lesson_status": "completed"}


def packaged(school: School, data: bytes | None = None, **more: object):  # type: ignore[no-untyped-def]
    course = school.packaged(data or scorm(), **more)
    who = school.learner(display_name="Asha Rao")
    school.enrol(course, who)
    return course, who


# ---------------------------------------------------------------------------- the launch


def test_a_launch_code_works_once_for_a_minute_on_one_host(school) -> None:
    course, who = packaged(school)
    first = school.launch(who, course)
    assert first.url.startswith("https://p") and ".content.test/launch?code=" in first.url
    cookie = first.entered.headers["set-cookie"]
    assert cookie.startswith("__Host-launch=")
    assert cookie.endswith("; Path=/; HttpOnly; Secure; SameSite=None; Partitioned")
    assert first.entered.headers["location"] == "/player"
    assert first.code not in cookie
    again = first.http.get("/launch", params={"code": first.code})
    assert again.status_code == 401

    late = Opened(ok(who("POST", f"{school.step(who, course)}/launch", json={}), 201), enter=False)
    with session_scope(school.org) as db:
        row = db.get(LaunchSession, uuid.UUID(late.id))
        row.code_expires_at -= timedelta(seconds=61)
    assert late.http.get("/launch", params={"code": late.code}).status_code == 401

    other = Opened(ok(who("POST", f"{school.step(who, course)}/launch", json={}), 201), enter=False)
    elsewhere = httpx.URL(other.url).copy_with(host="p" + "0" * 32 + ".content.test")
    assert other.http.get(str(elsewhere)).status_code == 401
    assert other.http.get("/launch", params={"code": other.code}).status_code == 303


def test_nothing_is_served_without_the_cookie(school) -> None:
    course, who = packaged(school)
    frame = school.launch(who, course)
    assert frame.http.get("/pkg/p0.html").status_code == 200
    frame.http.cookies.clear()
    for path in ("/player", "/player/data", "/pkg/p0.html", "/xapi/0/statements"):
        assert frame.http.get(path).status_code == 401
    for bad in ("x", "a.b.c", f"{school.org}.{frame.id}.wrong", f"nobody.{frame.id}.wrong"):
        r = frame.http.get("/pkg/p0.html", headers={"Cookie": f"__Host-launch={bad}"})
        assert r.status_code == 401


def test_one_package_cannot_open_another(school) -> None:
    course, who = packaged(school)
    second = school.packaged(scorm("Other"))
    school.enrol(second, who)
    one, two = school.launch(who, course), school.launch(who, second)
    assert one.origin != two.origin
    stolen = one.http.cookies["__Host-launch"]
    clean = Opened({"id": two.id, "url": two.url}, enter=False)
    r = clean.http.get("/pkg/p0.html", headers={"Cookie": f"__Host-launch={stolen}"})
    assert r.status_code == 401


def test_a_hostile_package_cannot_write_from_elsewhere_or_reach_the_api(school, client) -> None:
    course, who = packaged(school)
    frame = school.launch(who, course)
    body = {"item": 0, "seq": 1, "values": DONE}
    for origin in ("https://app.test", "https://evil.test", "null", ""):
        headers = {"Origin": origin} if origin else {}
        r = frame.http.post("/player/commit", json=body, headers=headers)
        assert code(r) == (403, "bad_origin")
    assert school.seen(who, course)["content"][0]["status"] == "started"
    # What the package holds opens nothing on the API, and the API trusts no package's origin.
    cookie = frame.http.cookies["__Host-launch"]
    for headers in ({"Cookie": f"__Host-launch={cookie}"}, {"Authorization": f"Bearer {cookie}"}):
        assert client()("GET", "/api/me", headers=headers).status_code == 401
    r = client()("POST", "/api/auth/refresh", headers={"Origin": frame.origin})
    assert code(r) == (403, "bad_origin")
    assert "access-control-allow-origin" not in r.headers
    policy = frame.http.get("/pkg/p0.html").headers["content-security-policy"]
    assert "connect-src 'self'" in policy and "allow-top-navigation" not in policy
    r = frame.http.get("/pkg/p0.html", headers={"Service-Worker": "script"})
    assert code(r) == (403, "no_service_workers")


def test_files_come_from_the_index_with_our_own_types(school) -> None:
    course, who = packaged(school)
    frame = school.launch(who, course)
    page = frame.http.get("/pkg/p0.html")
    assert page.headers["content-type"] == "text/html; charset=utf-8"
    assert page.headers["x-content-type-options"] == "nosniff"
    for path in ("no.html", "../secret", "%2e%2e/secret", "media", "P0.html"):
        assert frame.http.get(f"/pkg/{path}").status_code == 404
    for given, status, text in (
        ("bytes=2-4", 206, "234"), ("bytes=7-", 206, "789"), ("bytes=-2", 206, "89"),
        ("bytes=0-0", 206, "0"), ("bytes=50-", 416, ""), ("lines=1", 200, "0123456789"),
    ):  # fmt: skip
        r = frame.http.get("/pkg/media/clip.txt", headers={"Range": given})
        assert (r.status_code, r.text) == (status, text), given
    r = frame.http.head("/pkg/media/clip.txt")
    assert (r.headers["content-length"], r.text) == ("10", "")


def test_the_launch_lives_only_while_the_app_asks(school) -> None:
    course, who = packaged(school)
    frame = school.launch(who, course)
    assert ok(who("POST", f"/api/launches/{frame.id}/beat")) == {"done": False}
    stranger = school.learner()
    assert code(stranger("POST", f"/api/launches/{frame.id}/beat")) == (404, "not_found")
    # Opening it again elsewhere ends the first one.
    second = school.launch(who, course)
    assert frame.http.get("/player/data").status_code == 401
    assert code(who("POST", f"/api/launches/{frame.id}/beat")) == (409, "opened_elsewhere")
    with session_scope(school.org) as db:
        db.get(LaunchSession, uuid.UUID(second.id)).expires_at -= timedelta(minutes=16)
    assert second.commit(DONE).status_code == 401
    third = school.launch(who, course)
    assert third.data()["learner"]["name"] == "Asha Rao"
    ok(who("POST", "/api/auth/logout"), 204)
    assert third.http.get("/player/data").status_code == 401


def test_a_suspended_person_loses_an_open_package(school) -> None:
    course, who = packaged(school)
    frame = school.launch(who, course)
    boss = school.reader(None, "client_admin")
    path = f"/api/users/{who.user.id}"
    version = ok(boss("GET", path))["row_version"]
    ok(boss("PATCH", path, json={"status": "suspended", "row_version": version}))
    assert frame.http.get("/pkg/p0.html").status_code == 401


def test_a_staff_preview_is_never_counted(school) -> None:
    ware = school.package(scorm())
    frame = Opened(ok(school.lead("POST", f"/api/courseware/{ware['id']}/preview"), 201))
    assert frame.commit(DONE).json() == {"saved": True}
    assert ok(school.lead("POST", f"/api/launches/{frame.id}/beat")) == {"done": False}
    with session_scope(school.org) as db:
        assert db.query(PackageState).count() == 0


def test_a_bad_package_is_reported_with_its_reason(school) -> None:
    ware = school.package(b"PK\x03\x04 broken")
    assert (ware["status"], ware["reason"]) == ("failed", "not_a_zip")


def test_a_package_of_another_organisation_does_not_exist(school, client) -> None:
    ware = school.package(scorm())
    other = School(client)
    r = other.lead("POST", f"/api/courseware/{ware['id']}/preview")
    assert code(r) == (404, "not_found")
    assert ok(other.lead("GET", "/api/courseware")) == []


# ---------------------------------------------------------------------------- SCORM


def test_progress_resume_and_best_score(school) -> None:
    course, who = packaged(school)
    frame = school.launch(who, course)
    half = {
        "cmi.core.lesson_status": "incomplete", "cmi.suspend_data": "page=3",
        "cmi.core.session_time": "0000:00:20",
    }  # fmt: skip
    school.age(5)
    assert frame.commit(half).json() == {"saved": True}
    assert school.seen(who, course)["content"][0]["status"] == "started"

    frame = school.launch(who, course)
    [item] = frame.data()["items"]
    assert (item["values"]["cmi.suspend_data"], item["seconds"]) == ("page=3", 20)
    passed = {
        "cmi.core.lesson_status": "passed", "cmi.core.score.raw": "80",
        "cmi.core.session_time": "00:01:10.5",
    }  # fmt: skip
    frame.commit(passed)
    assert ok(who("POST", f"/api/launches/{frame.id}/beat")) == {"done": True}
    assert frame.data()["items"][0]["seconds"] == 90
    seen = school.seen(who, course)
    assert (seen["status"], seen["content"][0]["best_score"]) == ("done", 0.8)

    # Reopening, with a worse result or none, takes nothing away.
    frame = school.launch(who, course)
    frame.commit({"cmi.core.lesson_status": "incomplete", "cmi.core.score.raw": "10"})
    seen = school.seen(who, course)
    assert (seen["status"], seen["content"][0]["best_score"]) == ("done", 0.8)
    fresh = school.launch(who, course, fresh=True)
    assert fresh.data()["items"][0]["values"] == {}
    fresh.commit({"cmi.core.lesson_status": "failed", "cmi.core.score.raw": "10"})
    seen = school.seen(who, course)
    assert (seen["status"], seen["content"][0]["best_score"]) == ("done", 0.8)


def test_repeated_and_late_reports_are_ignored(school) -> None:
    course, who = packaged(school)
    frame = school.launch(who, course)
    school.age(5)
    assert frame.commit({"cmi.suspend_data": "2"}, seq=2).json() == {"saved": True}
    assert frame.commit({"cmi.suspend_data": "1"}, seq=1).json() == {"saved": False}
    assert frame.commit({"cmi.suspend_data": "2b"}, seq=2).json() == {"saved": False}
    assert frame.data()["items"][0]["values"] == {"cmi.suspend_data": "2"}


def test_every_item_must_be_finished(school) -> None:
    course, who = packaged(school, scorm("A", "B"))
    frame = school.launch(who, course)
    school.age(5)
    frame.commit({**DONE, "cmi.core.score.raw": "100"}, item=0, seq=1)
    assert school.seen(who, course)["content"][0]["status"] == "started"
    step = ok(who("GET", school.step(who, course)))
    assert [(p["title"], p["completed"]) for p in step["package"]] == [("A", True), ("B", False)]
    frame.commit({**DONE, "cmi.core.score.raw": "50"}, item=1, seq=1)
    seen = school.seen(who, course)["content"][0]
    assert (seen["status"], seen["best_score"]) == ("done", 0.75)
    assert code(frame.commit(DONE, item=2)) == (404, "not_found")


def test_the_package_sets_the_pass_mark_and_the_server_applies_it(school) -> None:
    extra = "<adlcp:masteryscore>70</adlcp:masteryscore>"
    course, who = packaged(school, scorm("A", extra=extra))
    frame = school.launch(who, course)
    school.age(5)
    frame.commit({"cmi.core.lesson_status": "passed", "cmi.core.score.raw": "60"})
    assert school.seen(who, course)["content"][0]["status"] == "started"
    frame.commit({"cmi.core.lesson_status": "failed", "cmi.core.score.raw": "75"})
    assert school.seen(who, course)["content"][0]["status"] == "done"


def test_scorm_2004(school) -> None:
    extra = (
        "<imsss:sequencing><imsss:objectives><imsss:primaryObjective satisfiedByMeasure='true'>"
        "<imsss:minNormalizedMeasure>0.6</imsss:minNormalizedMeasure></imsss:primaryObjective>"
        "</imsss:objectives></imsss:sequencing>"
    )
    course, who = packaged(school, scorm("A", version="2004 4th Edition", extra=extra))
    frame = school.launch(who, course)
    school.age(60)
    frame.commit(
        {
            "cmi.completion_status": "completed",
            "cmi.score.scaled": "0.5",
            "cmi.session_time": "PT5M",
        }
    )
    assert school.seen(who, course)["content"][0]["status"] == "started"
    frame.commit(
        {
            "cmi.completion_status": "completed",
            "cmi.score.scaled": "0.9",
            "cmi.session_time": "PT6M",
        }
    )
    seen = school.seen(who, course)["content"][0]
    assert (seen["status"], seen["best_score"]) == ("done", 0.9)
    assert frame.data()["items"][0]["seconds"] == 360


@pytest.mark.parametrize(
    "values", [{"other": "1"}, {"cmi.x\n": "1"}, {"cmi.suspend_data": "x" * 70_000}]
)
def test_values_that_are_not_scorm_are_refused(values, school) -> None:
    course, who = packaged(school)
    assert code(school.launch(who, course).commit(values)) == (422, "unknown_value")


# ---------------------------------------------------------------------------- xAPI and cmi5


def test_cmi5_moves_on_only_by_its_rule(school) -> None:
    course, who = packaged(school, cmi5("CompletedAndPassed"))
    frame = school.launch(who, course)
    school.age(5)
    [item] = frame.data()["items"]
    assert "Asha" not in item["src"] and "fetch=" in item["src"] and frame.code not in item["src"]
    r = frame.http.post("/xapi/0/fetch", headers={"Origin": frame.origin})
    assert set(r.json()) == {"auth-token"}
    data = frame.http.get("/xapi/0/activities/state?stateId=LMS.LaunchData").json()
    assert (data["moveOn"], data["masteryScore"], data["launchMode"]) == (
        "CompletedAndPassed", 0.8, "Normal",
    )  # fmt: skip
    ok(frame.state("completed"))
    ok(frame.state("passed", score={"scaled": 0.5}))
    assert school.seen(who, course)["content"][0]["status"] == "started"
    ok(frame.state("passed", score={"scaled": 0.9}, thing="https://x.test/somebody-else"))
    assert school.seen(who, course)["content"][0]["status"] == "started"
    ok(frame.state("passed", score={"scaled": 0.9}))
    seen = school.seen(who, course)["content"][0]
    assert (seen["status"], seen["best_score"]) == ("done", 0.9)


def test_xapi_keeps_documents_for_the_next_visit(school) -> None:
    course, who = packaged(school, tincan())
    frame = school.launch(who, course)
    path = "/xapi/0/activities/state?activityId=a&agent=b&stateId=resume"
    here = {"Origin": frame.origin, "Content-Type": "text/html"}
    assert frame.http.get(path).status_code == 404
    assert frame.http.put(path, content="<script>1</script>", headers=here).status_code == 204
    frame = school.launch(who, course)
    r = frame.http.get(path)
    # A stored page must not run when somebody opens its address.
    assert (r.text, r.headers["content-type"]) == (
        "<script>1</script>", "text/plain; charset=utf-8",
    )  # fmt: skip
    assert frame.http.get("/xapi/0/activities/state").json() == ["resume"]
    json_ = {"Origin": frame.origin, "Content-Type": "application/json"}
    other = path.replace("resume", "j")
    for body in ('{"a": 1, "b": 1}', '{"b": 2}'):
        assert frame.http.post(other, content=body, headers=json_).status_code == 204
    assert frame.http.get(other).json() == {"a": 1, "b": 2}
    assert frame.http.delete(path, headers=here).status_code == 204
    assert frame.http.get(path).status_code == 404
    assert code(frame.commit(DONE)) == (422, "wrong_standard")


# ---------------------------------------------------------------------------- plausibility


def report(**values: str) -> dict[str, str]:
    return {f"cmi.core.{k.replace('__', '.')}": v for k, v in values.items()}


def test_each_flag_rule(school) -> None:
    course, who = packaged(school, minutes=10)
    frame = school.launch(who, course)
    frame.commit(report(lesson_status="completed"))
    assert school.flags() == ["too_fast"]
    [flag] = ok(school.lead("GET", f"/api/courses/{course['id']}/people"))[0]["flags"]
    assert flag["code"] == "too_fast"
    ok(school.lead("POST", f"/api/attempt-flags/{flag['id']}/review"), 204)
    assert ok(school.lead("GET", f"/api/courses/{course['id']}/people"))[0]["flags"] == []

    for values, expected in (
        ([report(session_time="09:00:00")], "time_exceeds_clock"),
        ([report(score__raw="140")], "impossible_score"),
        ([report(score__raw="5", score__min="9", score__max="1")], "impossible_score"),
        ([report(lesson_status="completed"), report(lesson_status="incomplete")], "went_backwards"),
        ([report(session_time="00:01:00"), report(session_time="00:00:02")], "went_backwards"),
    ):
        person = school.learner()
        school.enrol(course, person)
        frame, before = school.launch(person, course), school.flags()
        school.age(10)
        for v in values:
            assert frame.commit(v).json() == {"saved": True}  # flagged, never refused
        added = list(school.flags())
        for f in before:
            added.remove(f)
        assert added == [expected], values


def test_an_honest_learner_gets_no_flag(school) -> None:
    course, who = packaged(school, minutes=10)
    frame = school.launch(who, course)
    school.age(12)
    frame.commit(report(lesson_status="incomplete", session_time="00:06:00"))
    frame.commit(report(lesson_status="passed", score__raw="90", session_time="00:12:00"))
    frame = school.launch(who, course)
    frame.commit(report(lesson_status="passed", score__raw="90", session_time="00:00:05"))
    assert school.flags() == []


@pytest.mark.parametrize(
    ("text", "seconds"),
    [("0001:02:03.45", 3723), ("PT1H2M3.4S", 3723), ("P1DT1S", 86401), ("PT", None), ("1h", None),
     ("00:99:00", None), ("", None)],
)  # fmt: skip
def test_reading_time(text: str, seconds: int | None) -> None:
    assert tracking.seconds_of(text) == seconds


def test_the_gateway_knows_no_other_address() -> None:
    from fastapi.testclient import TestClient

    http = TestClient(gateway(), base_url="https://x.content.test")
    for path in ("/docs", "/openapi.json", "/api/me", "/", "/player.js.map"):
        assert http.get(path).status_code == 404


def test_the_gateway_refuses_development_values_in_production(monkeypatch) -> None:
    from app.content_main import ContentSettings
    from app.core.config import ConfigError

    monkeypatch.setenv("SCK_ENVIRONMENT", "production")
    monkeypatch.setenv("SCK_CONTENT_DATABASE_URL", "postgresql://c:dev-only-content@db/swift")
    monkeypatch.setenv("SCK_S3_SECRET_KEY", "")
    with pytest.raises(ConfigError) as caught:
        ContentSettings()
    text = str(caught.value)
    assert "SCK_CONTENT_DATABASE_URL" in text and "SCK_S3_SECRET_KEY" in text
    assert "dev-only-content" not in text
