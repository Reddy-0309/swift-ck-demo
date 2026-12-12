"""Learning: courses, assignment, quizzes, certificates, hosted SCORM / xAPI / cmi5, reports."""

from __future__ import annotations

import io
import zipfile
from collections.abc import Iterator
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient

from app.core.db import Base, SessionLocal, engine
from app.main import create_app
from app.seed_platform import DEMO_PASSWORD, seed
from app.services.lms import samples


@pytest.fixture(scope="module")
def client() -> Iterator[TestClient]:
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    session = SessionLocal()
    try:
        seed(session, with_activity=False)
        session.commit()
    finally:
        session.close()
    with TestClient(create_app()) as c:
        yield c


def login(client: TestClient, username: str, home: str) -> dict[str, str]:
    r = client.post(
        "/api/auth/login", json={"username": username, "password": DEMO_PASSWORD, "tenant_id": home}
    )
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.fixture(scope="module")
def lead(client: TestClient) -> dict[str, str]:
    return login(client, "manoj.lnd", "logistics")


@pytest.fixture(scope="module")
def rider(client: TestClient) -> dict[str, str]:
    return login(client, "arjun.rider", "logistics")


@pytest.fixture(scope="module")
def supervisor(client: TestClient) -> dict[str, str]:
    return login(client, "deepa.supervisor", "logistics")


def make_course(client, lead, title="Safe pickups", **extra) -> dict:
    r = client.post("/api/lms/courses", json={"title": title, **extra}, headers=lead)
    assert r.status_code == 201, r.text
    return r.json()


def add(client, lead, cid, kind, title, config, **extra) -> dict:
    r = client.post(
        f"/api/lms/courses/{cid}/items",
        json={"kind": kind, "title": title, "config": config, **extra},
        headers=lead,
    )
    assert r.status_code == 201, r.text
    return r.json()


LESSON = {
    "blocks": [{"type": "heading", "text": "Check the label"}, {"type": "text", "text": "Read it."}]
}
QUIZ = {
    "pass_mark": 50,
    "questions": [
        {
            "id": "q1",
            "prompt": "Which guide do you follow?",
            "options": [{"id": "a", "text": "The approved one"}, {"id": "b", "text": "Any"}],
            "correct": ["a"],
            "explanation": "Only approved guides are current.",
        },
        {
            "id": "q2",
            "prompt": "Pick both safe actions",
            "options": [
                {"id": "a", "text": "Stop"},
                {"id": "b", "text": "Ask"},
                {"id": "c", "text": "Guess"},
            ],
            "correct": ["a", "b"],
        },
    ],
}


def upload(client, lead, cid, data: bytes, name="pkg.zip") -> dict:
    return client.post(
        f"/api/lms/courses/{cid}/packages",
        files={"file": (name, data, "application/zip")},
        data={"minutes": "10"},
        headers=lead,
    )


def test_only_course_managers_can_build(client, rider):
    r = client.post("/api/lms/courses", json={"title": "Nope"}, headers=rider)
    assert r.status_code == 403
    assert client.get("/api/lms/courses", headers=rider).status_code == 403


def test_course_lifecycle_quiz_and_certificate(client, lead, rider):
    course = make_course(client, lead, pass_mark=60, sequential=True)
    cid = course["id"]
    assert course["status"] == "draft"
    assert client.post(f"/api/lms/courses/{cid}/publish", headers=lead).status_code == 409  # empty

    course = add(client, lead, cid, "lesson", "Read first", LESSON, minutes=5)
    course = add(client, lead, cid, "quiz", "Check", QUIZ, minutes=5)
    course = add(client, lead, cid, "link", "Watch", {"url": "https://example.org/video"})
    lesson, quiz, link = course["items"]
    assert [i["kind"] for i in course["items"]] == ["lesson", "quiz", "link"]

    rule = client.post(
        f"/api/lms/courses/{cid}/assignments",
        json={"audience": "role", "value": "delivery_associate", "due_days": 7},
        headers=lead,
    )
    assert rule.status_code == 201 and rule.json()["enrolled"] == 0  # draft: nothing yet
    assert client.post(f"/api/lms/courses/{cid}/publish", headers=lead).status_code == 200

    mine = client.get("/api/learn/courses", headers=rider).json()
    row = next(c for c in mine["assigned"] if c["id"] == cid)
    assert row["status"] == "not_started" and row["due_at"]

    detail = client.get(f"/api/learn/courses/{cid}", headers=rider).json()
    assert [i["locked"] for i in detail["items"]] == [False, True, True]
    assert client.get(f"/api/learn/items/{quiz['id']}", headers=rider).status_code == 409

    done = client.post(f"/api/learn/items/{lesson['id']}/complete", headers=rider).json()
    assert done["progress"] == 33 and done["status"] == "in_progress"

    shown = client.get(f"/api/learn/items/{quiz['id']}", headers=rider).json()
    assert "correct" not in str(shown["body"]["questions"])
    assert shown["body"]["questions"][1]["multiple"] is True

    bad = client.post(
        f"/api/learn/items/{quiz['id']}/submit",
        json={"answers": {"q1": ["b"], "q2": ["a"]}},
        headers=rider,
    ).json()
    assert bad["passed"] is False and bad["score"] == 0
    good = client.post(
        f"/api/learn/items/{quiz['id']}/submit",
        json={"answers": {"q1": ["a"], "q2": ["b", "a"]}},
        headers=rider,
    ).json()
    assert good["passed"] is True and good["score"] == 100 and good["tries"] == 2
    assert good["results"][0]["explanation"].startswith("Only approved")

    final = client.post(f"/api/learn/items/{link['id']}/complete", headers=rider).json()
    assert final["status"] == "completed" and final["progress"] == 100
    assert final["certificate_id"]

    cert = client.get(f"/api/learn/certificates/{final['certificate_id']}", headers=rider).json()
    assert cert["number"].startswith("LOGI-") and cert["course_title"] == "Safe pickups"
    public = client.get(f"/api/lms/verify/{cert['verify_code']}")
    assert public.status_code == 200 and public.json()["valid"] is True
    assert client.get("/api/lms/verify/not-a-code").status_code == 404

    # A published course with results cannot be deleted, only archived.
    assert client.delete(f"/api/lms/courses/{cid}", headers=lead).status_code == 409
    assert client.post(f"/api/lms/courses/{cid}/archive", headers=lead).status_code == 200


def test_standing_rules_reach_people_who_look_later(client, lead, supervisor, rider):
    course = make_course(client, lead, "Hub safety")
    cid = course["id"]
    add(client, lead, cid, "lesson", "Basics", LESSON)
    client.post(f"/api/lms/courses/{cid}/assignments", json={"audience": "all"}, headers=lead)
    client.post(f"/api/lms/courses/{cid}/publish", headers=lead)
    for who in (supervisor, rider):
        ids = [c["id"] for c in client.get("/api/learn/courses", headers=who).json()["assigned"]]
        assert cid in ids


def test_self_enrolment_only_when_allowed(client, lead, supervisor):
    closed = make_course(client, lead, "Closed course")
    add(client, lead, closed["id"], "lesson", "One", LESSON)
    client.post(f"/api/lms/courses/{closed['id']}/publish", headers=lead)
    assert (
        client.post(f"/api/learn/courses/{closed['id']}/enrol", headers=supervisor).status_code
        == 403
    )

    open_ = make_course(client, lead, "Open course", self_enrol=True)
    add(client, lead, open_["id"], "lesson", "One", LESSON)
    client.post(f"/api/lms/courses/{open_['id']}/publish", headers=lead)
    cat = client.get("/api/learn/courses", headers=supervisor).json()["catalogue"]
    assert open_["id"] in [c["id"] for c in cat]
    assert (
        client.post(f"/api/learn/courses/{open_['id']}/enrol", headers=supervisor).status_code
        == 201
    )


def test_other_organisations_cannot_see_courses(client, lead):
    course = make_course(client, lead, "Private to logistics")
    other = login(client, "anita.lnd", "manufacturing")
    assert client.get(f"/api/lms/courses/{course['id']}", headers=other).status_code == 404
    assert course["id"] not in [
        c["id"] for c in client.get("/api/lms/courses", headers=other).json()
    ]


def test_reordering_and_deleting_steps(client, lead):
    course = make_course(client, lead, "Reorder me")
    cid = course["id"]
    course = add(client, lead, cid, "lesson", "A", LESSON)
    course = add(client, lead, cid, "lesson", "B", LESSON)
    a, b = course["items"]
    r = client.put(
        f"/api/lms/courses/{cid}/order", json={"item_ids": [b["id"], a["id"]]}, headers=lead
    )
    assert [i["title"] for i in r.json()["items"]] == ["B", "A"]
    assert (
        client.put(
            f"/api/lms/courses/{cid}/order", json={"item_ids": [a["id"]]}, headers=lead
        ).status_code
        == 422
    )
    r = client.delete(f"/api/lms/items/{b['id']}", headers=lead)
    assert [i["title"] for i in r.json()["items"]] == ["A"] and r.json()["items"][0]["ordinal"] == 1


def test_step_content_is_validated(client, lead):
    cid = make_course(client, lead, "Validation")["id"]
    r = client.post(
        f"/api/lms/courses/{cid}/items",
        json={
            "kind": "quiz",
            "title": "Q",
            "config": {
                "questions": [
                    {"prompt": "x", "options": [{"text": "a"}, {"text": "b"}], "correct": []}
                ]
            },
        },
        headers=lead,
    )
    assert r.status_code == 422
    r = client.post(
        f"/api/lms/courses/{cid}/items",
        json={"kind": "link", "title": "L", "config": {"url": "javascript:alert(1)"}},
        headers=lead,
    )
    assert r.status_code == 422


# ------------------------------------------------------------------ hosted packages


def package_course(client, lead, data: bytes) -> tuple[str, dict]:
    cid = make_course(client, lead, "Package course")["id"]
    r = upload(client, lead, cid, data)
    assert r.status_code == 201, r.text
    item = r.json()["items"][0]
    client.post(f"/api/lms/courses/{cid}/assignments", json={"audience": "all"}, headers=lead)
    client.post(f"/api/lms/courses/{cid}/publish", headers=lead)
    return cid, item


@pytest.mark.parametrize("name,standard", [("scorm12", "scorm12"), ("scorm2004", "scorm2004")])
def test_scorm_packages_launch_and_track(client, lead, rider, name, standard):
    cid, item = package_course(client, lead, samples.SAMPLES[name]())
    assert item["package"]["standard"] == standard

    launch = client.post(f"/api/learn/items/{item['id']}/launch", headers=rider).json()
    page = client.get(launch["url"])
    assert page.status_code == 200
    assert "sandbox" in page.headers["content-security-policy"]
    assert "window.__SCK" in page.text and "API_1484_11" in page.text  # the API is provided
    assert "Check your understanding" in page.text

    track = launch["url"].rsplit("/", 1)[0] + "/__track"
    key = "cmi.core" if standard == "scorm12" else "cmi"
    cmi = (
        {
            "cmi.core.lesson_status": "passed",
            "cmi.core.score.raw": "80",
            "cmi.core.session_time": "00:02:30",
        }
        if standard == "scorm12"
        else {
            "cmi.completion_status": "completed",
            "cmi.success_status": "passed",
            "cmi.score.scaled": "0.8",
        }
    )
    assert key
    r = client.post(
        track,
        content=__import__("json").dumps({"cmi": cmi, "final": True}),
        headers={"Content-Type": "text/plain"},
    )
    assert r.status_code == 200 and r.json()["status"] == "passed"

    course = client.get(f"/api/learn/courses/{cid}", headers=rider).json()
    assert course["status"] == "completed" and course["score"] == 80
    # Opening the finished module again does not undo the result.
    again = client.post(
        track,
        content='{"cmi":{"cmi.core.lesson_status":"incomplete","cmi.completion_status":"incomplete","cmi.success_status":"unknown"}}',
    )
    assert again.status_code == 200
    assert client.get(f"/api/learn/courses/{cid}", headers=rider).json()["status"] == "completed"


def test_launch_links_are_scoped(client, lead, rider, supervisor):
    cid, item = package_course(client, lead, samples.scorm12())
    launch = client.post(f"/api/learn/items/{item['id']}/launch", headers=rider).json()
    token_url = launch["url"]
    assert client.get(token_url.replace("/play/", "/play/x")).status_code == 401
    # Files outside the package, and traversal attempts, are not served.
    base = token_url.rsplit("/", 1)[0]
    assert client.get(f"{base}/missing.html").status_code == 404
    assert client.get(f"{base}/..%2f..%2fetc/passwd").status_code in {404, 400}
    # A learner who is not enrolled cannot launch.
    other = login(client, "anita.lnd", "manufacturing")
    assert client.post(f"/api/learn/items/{item['id']}/launch", headers=other).status_code in {
        403,
        404,
    }


def test_xapi_and_cmi5_report_through_the_statement_endpoint(client, lead, rider):
    for name in ("xapi", "cmi5"):
        cid, item = package_course(client, lead, samples.SAMPLES[name]())
        launch = client.post(f"/api/learn/items/{item['id']}/launch", headers=rider).json()
        query = parse_qs(urlparse(launch["url"]).query)
        endpoint = query["endpoint"][0]
        assert endpoint.endswith("/") and "actor" in query
        assert ("fetch" in query) == (name == "cmi5")
        if name == "cmi5":
            fetched = client.post(urlparse(query["fetch"][0]).path)
            assert fetched.status_code == 200 and "auth-token" in fetched.json()
        statements = urlparse(endpoint).path + "statements"
        verb = "http://adlnet.gov/expapi/verbs/"
        r = client.post(
            statements, json={"verb": {"id": verb + "initialized"}, "object": {"id": "x"}}
        )
        assert r.status_code == 200
        r = client.post(
            statements,
            json={
                "verb": {"id": verb + "passed"},
                "object": {"id": "x"},
                "result": {"success": True, "score": {"scaled": 0.9}},
            },
        )
        assert r.status_code == 200 and len(r.json()) == 1
        course = client.get(f"/api/learn/courses/{cid}", headers=rider).json()
        assert course["status"] == "completed" and course["score"] == 90
        state = urlparse(endpoint).path + "activities/state?stateId=bookmark"
        assert client.put(state, content='{"page":2}').status_code == 204
        assert client.get(state).json() == {"page": 2}


def test_sandboxed_content_can_pass_cors_preflight(client):
    r = client.options(
        "/api/lms/xapi/anything/statements",
        headers={
            "Origin": "null",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type,x-experience-api-version",
        },
    )
    assert r.status_code == 204
    assert r.headers["access-control-allow-origin"] == "*"
    assert "x-experience-api-version" in r.headers["access-control-allow-headers"].lower()


def test_bad_packages_are_refused_with_a_reason(client, lead):
    cid = make_course(client, lead, "Bad zips")["id"]
    empty = io.BytesIO()
    with zipfile.ZipFile(empty, "w") as zf:
        zf.writestr("readme.txt", "no manifest")
    r = upload(client, lead, cid, empty.getvalue())
    assert r.status_code == 422 and "imsmanifest" in r.text
    assert upload(client, lead, cid, b"not a zip").status_code == 422

    slip = io.BytesIO()
    with zipfile.ZipFile(slip, "w") as zf:
        zf.writestr("../evil.html", "x")
        zf.writestr("imsmanifest.xml", "<manifest/>")
    assert upload(client, lead, cid, slip.getvalue()).status_code == 422


# ------------------------------------------------------------------ reports


def test_reports_count_learners_and_export(client, lead, rider):
    cid = make_course(client, lead, "Reported")["id"]
    course = add(client, lead, cid, "lesson", "Only step", LESSON)
    add(client, lead, cid, "quiz", "Quiz", QUIZ)
    client.post(
        f"/api/lms/courses/{cid}/assignments", json={"audience": "all", "due_days": 3}, headers=lead
    )
    client.post(f"/api/lms/courses/{cid}/publish", headers=lead)
    client.get("/api/learn/courses", headers=rider)  # joins via the rule
    quiz = client.get(f"/api/lms/courses/{cid}", headers=lead).json()["items"][1]
    client.post(f"/api/learn/items/{course['items'][0]['id']}/complete", headers=rider)
    client.post(
        f"/api/learn/items/{quiz['id']}/submit",
        json={"answers": {"q1": ["b"], "q2": ["a"]}},
        headers=rider,
    )

    rep = client.get(f"/api/lms/reports/courses/{cid}", headers=lead).json()
    assert rep["summary"]["enrolled"] >= 1
    me = next(r for r in rep["learners"] if r["name"].startswith("Arjun"))
    assert me["status"] == "in_progress" and me["progress"] == 50
    assert rep["questions"][0]["correct_rate"] == 0
    assert rep["items"][1]["started"] == 1

    csv = client.get(f"/api/lms/reports/courses/{cid}/export.csv", headers=lead)
    assert csv.headers["content-type"].startswith("text/csv") and "Arjun" in csv.text

    ov = client.get("/api/lms/reports/overview", headers=lead).json()
    assert ov["learners"] >= 1 and ov["enrolments"] >= 1 and len(ov["trend"]) == 12
    assert any(c["id"] == cid for c in ov["by_course"])


def test_previews_do_not_count_in_reports(client, lead):
    cid = make_course(client, lead, "Preview only")["id"]
    item = add(client, lead, cid, "lesson", "One", LESSON)["items"][0]
    client.post(f"/api/lms/courses/{cid}/publish", headers=lead)
    assert client.get(f"/api/learn/courses/{cid}", headers=lead).status_code == 200
    client.post(f"/api/learn/items/{item['id']}/complete", headers=lead)
    assert (
        client.get(f"/api/lms/reports/courses/{cid}", headers=lead).json()["summary"]["enrolled"]
        == 0
    )


def test_course_can_start_from_a_programme(client, lead):
    progs = client.get("/api/programmes", headers=lead)
    assert progs.status_code == 200, progs.text
    code = progs.json()[0]["code"]
    course = client.post(f"/api/lms/from-programme/{code}", headers=lead).json()
    assert course["programme_code"] == code and course["items"]
    assert all(i["kind"] == "lesson" and i["task_ids"] is not None for i in course["items"])


def test_guides_point_back_to_the_learning_that_teaches_them(client, lead, rider):
    cid = make_course(client, lead, "Pickups in depth")["id"]
    add(client, lead, cid, "lesson", "Damaged parcels", LESSON, task_ids=["T-PICKUP"])
    client.post(f"/api/lms/courses/{cid}/assignments", json={"audience": "all"}, headers=lead)
    client.post(f"/api/lms/courses/{cid}/publish", headers=lead)
    client.get("/api/learn/courses", headers=rider)
    found = client.get("/api/learn/by-task/T-PICKUP", headers=rider).json()
    assert any(
        f["course_id"] == cid and f["item_title"] == "Damaged parcels" and not f["done"]
        for f in found
    )
    assert client.get("/api/learn/by-task/T-NOTHING", headers=rider).json() == []
    # the course page shows whether the guide is open to this learner's job
    detail = client.get(f"/api/learn/courses/{cid}", headers=rider).json()
    guide = detail["items"][0]["guides"][0]
    assert guide["task_id"] == "T-PICKUP" and guide["available"] is True
