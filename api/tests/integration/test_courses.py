"""P4.1: versions, tracks, visibility and links between courses and guides."""

from __future__ import annotations

import uuid

import pytest

from tests.school import School, enrolments_of, lesson
from tests.team import audit_of, code, ok


@pytest.mark.parametrize(
    ("track", "visibility", "ordered"),
    [("onboarding", "private", True), ("compliance", "private", True),
     ("sales", "catalogue", False), ("university", "cohort", True)],
)  # fmt: skip
def test_each_track_starts_in_its_own_way(track, visibility, ordered, school) -> None:
    made = school.course(track=track)
    assert (made["track"], made["visibility"]) == (track, visibility)
    assert (made["draft"]["ordered"], made["draft"]["number"]) == (ordered, 1)


def test_a_course_goes_live_and_a_learner_finishes_it(school) -> None:
    course = school.live(lesson("One"), lesson("Two", required=False), ordered=True)
    who = school.learner()
    school.enrol(course, who, start=False)
    [card] = ok(who("GET", "/api/learn"))["mine"]
    assert (card["status"], card["steps"], card["steps_done"]) == ("enrolled", 1, 0)
    assert [s["status"] for s in school.seen(who, course)["content"]] == ["locked", "locked"]
    ok(who("POST", f"/api/learn/courses/{course['id']}/start"), 204)
    assert [s["status"] for s in school.seen(who, course)["content"]] == ["open", "locked"]
    second = school.step(who, course, 1)
    assert code(who("GET", second)) == (403, "step_locked")
    first = school.step(who, course)
    assert ok(who("GET", first))["lesson"][0]["text"] == "Wear gloves."
    ok(who("POST", f"{first}/done"), 204)
    ok(who("POST", f"{first}/done"), 204)
    after = school.seen(who, course)
    assert (after["status"], after["steps_done"]) == ("done", 1)
    assert [s["status"] for s in after["content"]] == ["done", "open"]
    assert audit_of(school.org, "enrolment.completed") == [{"course_id": course["id"], "number": 1}]


def test_people_in_progress_keep_their_version(school) -> None:
    course = school.live(lesson("Old one"), lesson("Shared"), ordered=False)
    early, late, done = school.learner(), school.learner(), school.learner()
    school.enrol(course, early, done)
    school.enrol(course, late, start=False)
    for i in (0, 1):
        ok(done("POST", f"{school.step(done, course, i)}/done"), 204)
    ok(early("POST", f"{school.step(early, course, 1)}/done"), 204)

    draft = ok(school.lead("POST", f"/api/courses/{course['id']}/draft"), 201)
    keys = [s["key"] for s in draft["draft"]["steps"]]
    assert keys == [s["key"] for s in course["published"]["steps"]]
    newer = school.publish_course(
        school.save(draft, lesson("Shared", key=keys[1]), lesson("New one"))
    )
    assert newer["published"]["number"] == 2

    ok(late("POST", f"/api/learn/courses/{course['id']}/start"), 204)
    assert [s["title"] for s in school.seen(late, course)["content"]] == ["Shared", "New one"]
    seen = school.seen(early, course)
    assert [s["title"] for s in seen["content"]] == ["Old one", "Shared"]
    assert seen["newer_version"] is True
    assert school.seen(done, course)["status"] == "done"

    # Staff can move them. What is finished stays finished, because the step kept its key.
    assert ok(school.lead("POST", f"/api/courses/{course['id']}/move"))["moved"] == 1
    seen = school.seen(early, course)
    assert [(s["title"], s["status"]) for s in seen["content"]] == [
        ("Shared", "done"), ("New one", "open"),
    ]  # fmt: skip
    assert [s["title"] for s in school.seen(done, course)["content"]] == ["Old one", "Shared"]


def test_a_published_version_never_changes(school) -> None:
    course = school.live()
    version = course["published"]
    body = {"title": "x", "language": "en", "steps": [], "row_version": version["row_version"]}
    path = f"/api/course-versions/{version['id']}"
    assert code(school.lead("PUT", path, json=body)) == (409, "not_a_draft")
    assert code(school.lead("DELETE", path)) == (409, "not_a_draft")


def test_a_draft_is_checked_before_it_is_published(school) -> None:
    course = school.course()
    empty = school.save(
        course,
        {"title": "L", "body": {"kind": "lesson"}, "required": False},
        {"title": "Q", "body": {"kind": "quiz"}, "required": False},
        {"title": "A", "body": {"kind": "assignment"}, "required": False},
        {"title": "P", "body": {"kind": "package"}, "required": False},
        {"title": "V", "body": {"kind": "video"}, "required": False},
    )
    draft = empty["draft"]
    assert [p["code"] for p in draft["problems"]] == [
        "no_required_step", "empty_lesson", "no_questions", "no_rubric", "package_not_ready",
        "video_not_ready",
    ]  # fmt: skip
    r = school.lead(
        "POST",
        f"/api/course-versions/{draft['id']}/publish",
        json={"row_version": draft["row_version"]},
    )
    assert code(r) == (422, "course_not_ready")


def test_two_editors_do_not_overwrite_each_other(school) -> None:
    course = school.course()
    school.save(course, lesson())
    stale = {**course["draft"], "steps": []}
    body = {k: stale[k] for k in ("title", "language", "ordered", "steps", "row_version")}
    r = school.lead("PUT", f"/api/course-versions/{stale['id']}", json=body)
    assert code(r) == (409, "stale")


def test_who_sees_a_course(school) -> None:
    course = school.live()
    one, two = school.learner(), school.learner()
    path = f"/api/learn/courses/{course['id']}"

    def catalogue(who) -> list[str]:  # type: ignore[no-untyped-def]
        return [c["id"] for c in ok(who("GET", "/api/learn"))["catalogue"]]

    assert (catalogue(one), code(one("GET", path))) == ([], (404, "not_found"))
    assert code(one("POST", f"{path}/join")) == (404, "not_found")
    group = school.group("Batch A", [one])
    ok(school.settings(course, visibility="cohort", group_ids=[group]))
    assert (catalogue(one), catalogue(two)) == ([course["id"]], [])
    assert code(two("POST", f"{path}/join")) == (404, "not_found")
    ok(one("POST", f"{path}/join"), 204)
    ok(school.settings(course, visibility="catalogue"))
    assert (catalogue(one), catalogue(two)) == ([], [course["id"]])
    ok(school.lead("POST", f"/api/courses/{course['id']}/archive"))
    assert catalogue(two) == []
    assert school.seen(one, course)["status"] == "enrolled"
    assert code(one("POST", f"{path}/start")) == (409, "course_closed")


def test_who_writes_courses_can_choose_from_the_published_guides(school, client) -> None:
    other = School(client)
    draft = school.draft()
    assert ok(school.lead("GET", "/api/course-guides")) == []
    live = school.publish(draft, minor=False)
    [choice] = ok(school.lead("GET", "/api/course-guides"))
    assert (choice["id"], choice["title"]) == (live["guide_id"], live["title"])
    assert ok(other.lead("GET", "/api/course-guides")) == []
    assert code(school.learner()("GET", "/api/course-guides")) == (403, "missing_capability")


def test_guide_links_work_both_ways_and_a_withdrawn_guide_disappears(school) -> None:
    guide = school.publish(school.draft(), minor=False)
    course = school.live(lesson("Restart", guide_ids=[guide["guide_id"]]))
    who = school.learner(work_role="operator")
    school.enrol(course, who)
    [link] = school.seen(who, course)["content"][0]["guides"]
    assert link["title"] == "Pump restart"
    path = f"/api/learn/guides/{link['key']}/courses"
    assert [c["id"] for c in ok(who("GET", path))] == [course["id"]]
    outsider = school.learner(work_role="operator")
    assert ok(outsider("GET", path)) == []

    impact = ok(school.author("GET", f"/api/versions/{guide['id']}/impact"))
    assert impact["dependents"] == [
        {"kind": "course", "count": 1, "names": [course["published"]["title"]], "hidden": False}
    ]
    ok(school.post(school.sme, guide, "withdraw", reason="Wrong valve"))
    assert school.seen(who, course)["content"][0]["guides"] == []
    assert ok(who("GET", path)) == []
    now = ok(school.lead("GET", f"/api/courses/{course['id']}"))["published"]
    assert [p["code"] for p in now["problems"]] == ["guide_not_live"]


def test_a_course_of_another_organisation_does_not_exist(school, client) -> None:
    other = School(client)
    course = school.live()
    draft = school.course()["draft"]
    bank = school.bank()
    who = other.learner()
    for r in (
        other.lead("GET", f"/api/courses/{course['id']}"),
        other.lead("POST", f"/api/courses/{course['id']}/draft"),
        other.lead("GET", f"/api/courses/{course['id']}/people"),
        other.lead("GET", f"/api/question-banks/{bank}"),
        who("GET", f"/api/learn/courses/{course['id']}"),
        who("POST", f"/api/learn/courses/{course['id']}/join"),
    ):
        assert code(r) == (404, "not_found")
    body = {"title": "x", "language": "en", "steps": [], "row_version": draft["row_version"]}
    r = other.lead("PUT", f"/api/course-versions/{draft['id']}", json=body)
    assert code(r) == (404, "not_found")
    # Nor can one organisation's step use another one's material.
    mine = other.course()
    step = {"title": "Q", "body": {"kind": "quiz"}, "bank_id": bank}
    body = {"title": "x", "language": "en", "steps": [step], "row_version": 1}
    r = other.lead("PUT", f"/api/course-versions/{mine['draft']['id']}", json=body)
    assert code(r) == (404, "not_found")
    assert ok(other.lead("GET", "/api/courses")) != ok(school.lead("GET", "/api/courses"))
    assert enrolments_of(other.org) == []


def test_unknown_ids(school) -> None:
    course = school.course()
    r = school.settings(course, requires=[str(uuid.uuid4())])
    assert code(r) == (404, "not_found")
