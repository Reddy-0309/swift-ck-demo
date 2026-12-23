"""P5.3 client review, P5.4 change requests and P5.8 the release gate."""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor

import psycopg
import pytest

from tests.school import LESSON, movie, scorm
from tests.studio import Studio, pdf, sql
from tests.team import code, ok, run_jobs


def pin(studio: Studio, build: str, **body: object) -> str:
    full = {"category": "content", "anchor": {}, "body": "Please change this", **body}
    made = ok(studio.reviewer("POST", f"/api/client/builds/{build}/comments", json=full), 201)
    return str(made["id"])


def comment(studio: Studio, build: str, **body: object) -> str:
    full = {"category": "content", "anchor": {}, "body": "Internal thought", **body}
    return str(ok(studio.author("POST", f"/api/builds/{build}/comments", json=full), 201)["id"])


def test_a_client_never_sees_anything_internal(studio: Studio) -> None:
    p = studio.project()
    item = p["deliverables"][0]
    secret = "margin is thin"
    build = studio.build(
        item["id"], kind="storyboard", internal_note=secret, note="First version",
        scenes=[{"title": "One", "screen": "Text"}],
    )  # fmt: skip
    path = f"/api/client/builds/{build}"
    assert studio.reviewer("GET", path).status_code == 404  # not shared yet
    assert ok(studio.reviewer("GET", "/api/client/builds")) == []
    ok(studio.pm("POST", f"/api/builds/{build}/share"), 204)
    hidden = comment(studio, build, internal=True, body=secret)
    shared = comment(studio, build, body="We chose this photo for a reason")
    ok(
        studio.author(
            "POST", f"/api/pins/{shared}/replies", json={"body": secret, "internal": True}
        ),
        201,
    )
    ok(studio.author("POST", f"/api/pins/{shared}/replies", json={"body": "See page 2"}), 201)
    seen = ok(studio.reviewer("GET", path))
    everything = json.dumps(seen) + json.dumps(ok(studio.reviewer("GET", "/api/client/builds")))
    everything += json.dumps(ok(studio.reviewer("GET", "/api/client/projects")))
    assert secret not in everything
    assert not {"internal_note", "internal", "made_by", "tasks", "crew"} & set(seen)
    assert [(x["body"], len(x["replies"])) for x in seen["pins"]] == [
        ("We chose this photo for a reason", 1)
    ]
    assert ok(studio.reviewer("GET", "/api/client/builds"))[0]["open_comments"] == 1
    # Neither can it be reached by its id.
    answer = {"body": "What is this?"}
    assert (
        studio.reviewer("POST", f"/api/client/pins/{hidden}/replies", json=answer).status_code
        == 404
    )
    state = {"state": "resolved", "row_version": 1}
    assert studio.reviewer("PUT", f"/api/pins/{hidden}/state", json=state).status_code == 404
    # A client cannot mark a comment as internal, and has none of the staff's screens.
    sent = {"category": "content", "anchor": {}, "body": "x", "internal": True}
    assert studio.reviewer("POST", f"{path}/comments", json=sent).status_code == 422
    for closed in ("projects", f"projects/{p['id']}", f"builds/{build}", "briefs"):
        assert studio.reviewer("GET", f"/api/{closed}").status_code == 403


def test_a_client_cannot_edit(studio: Studio) -> None:
    p = studio.project()
    item = p["deliverables"][0]
    build = studio.storyboard(item["id"])
    tries = [
        ("POST", f"/api/deliverables/{item['id']}/builds", {"kind": "storyboard", "scenes": []}),
        ("POST", f"/api/builds/{build}/share", None),
        ("POST", f"/api/deliverables/{item['id']}/move", {}),
        ("PUT", f"/api/builds/{build}/release/text", {}),
        ("POST", f"/api/builds/{build}/release", {"decision": "approved"}),
        ("PUT", f"/api/projects/{p['id']}", {}),
        ("PUT", f"/api/project-tasks/{item['tasks'][0]['id']}/done", {"done": True}),
    ]
    assert {studio.reviewer(m, path, json=body).status_code for m, path, body in tries} == {403}


def test_a_new_build_needs_a_new_sign_off(studio: Studio) -> None:
    p = studio.project()
    studio.forward(p, "Storyboard")
    item = studio.item(p)
    studio.do_tasks(item)
    first = studio.storyboard(item["id"], "Version one")
    studio.decide(first)
    assert studio.item(p)["blockers"] == []
    second = studio.storyboard(item["id"], "Version two")
    assert studio.item(p)["blockers"] == ["client_signoff_missing"]
    assert studio.item(p)["round"] == 2
    old = ok(studio.reviewer("GET", f"/api/client/builds/{first}"))
    assert (old["superseded"], old["may_sign"]) == (True, False)
    late = studio.reviewer(
        "POST", f"/api/client/builds/{first}/decision", json={"decision": "approved"}
    )
    assert code(late) == (409, "build_superseded")
    # Asking for changes needs words, and is not an approval.
    path = f"/api/client/builds/{second}/decision"
    assert studio.reviewer("POST", path, json={"decision": "changes"}).status_code == 422
    studio.decide(second, "changes", "The second scene is wrong")
    assert code(studio.try_move(p, "Prototype")) == (409, "client_signoff_missing")
    studio.decide(second)
    ok(studio.try_move(p, "Prototype"), 204)


def test_the_sign_off_is_tied_to_the_hash_in_the_database(studio: Studio) -> None:
    p = studio.project()
    studio.forward(p, "Storyboard")
    build = studio.storyboard(studio.item(p)["id"])
    studio.decide(build)
    signed = sql(
        "SELECT s.build_hash = b.sha256 FROM core.sign_offs s JOIN core.builds b"
        " ON b.id = s.build_id WHERE b.id = %s", build,
    )  # fmt: skip
    assert signed == [(True,)]
    columns = [
        r[0]
        for r in sql(
            "SELECT column_name FROM information_schema.columns WHERE table_schema = 'core'"
            " AND table_name = 'sign_offs' ORDER BY ordinal_position"
        )
    ]
    listed = ", ".join(columns)
    values = {c: c for c in columns} | {"id": "gen_random_uuid()"}
    copy = "INSERT INTO core.sign_offs ({0}) SELECT {1} FROM core.sign_offs WHERE build_id = %s"
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        other = ", ".join((values | {"build_hash": "'another'"}).values())
        sql(copy.format(listed, other), build)
    with pytest.raises(psycopg.errors.CheckViolation, match="not_own_work"):
        own = ", ".join((values | {"by_ref": "maker_refs[1]"}).values())
        sql(copy.format(listed, own), build)
    with pytest.raises(psycopg.errors.CheckViolation, match=r"cannot be changed|keeps its hash"):
        sql("UPDATE core.builds SET sha256 = 'x' WHERE id = %s", build)
    with pytest.raises(psycopg.errors.CheckViolation, match="cannot be changed"):
        sql("UPDATE core.builds SET scenes = '[]' WHERE id = %s", build)


def test_staff_cannot_sign_for_the_client(studio: Studio) -> None:
    p = studio.project()
    studio.forward(p, "Storyboard")
    build = studio.storyboard(studio.item(p)["id"])
    path = f"/api/client/builds/{build}/decision"
    for who in (studio.pm, studio.author, studio.qa):
        assert who("POST", path, json={"decision": "approved"}).status_code == 403


def test_pins_on_a_pdf_are_fractions_of_the_page(studio: Studio) -> None:
    """The place is kept as sent, so it is the same at every size of the window."""
    p = studio.project()
    item = p["deliverables"][0]
    upload = studio.upload(studio.author, "review", "deck.pdf", pdf(2))
    build = studio.build(item["id"], kind="pdf", target_id=upload)
    ok(studio.pm("POST", f"/api/builds/{build}/share"), 204)
    seen = ok(studio.reviewer("GET", f"/api/client/builds/{build}"))
    assert [(x["number"], x["width"], x["height"]) for x in seen["pages"]] == [
        (1, 1600, 900), (2, 1600, 900),
    ]  # fmt: skip
    where = {"page": 2, "x": 0.31, "y": 0.755}
    pin(studio, build, anchor=where)
    kept = ok(studio.reviewer("GET", f"/api/client/builds/{build}"))["pins"][0]["anchor"]
    assert {k: v for k, v in kept.items() if v is not None} == where
    path = f"/api/client/builds/{build}/comments"
    base = {"category": "design", "body": "x"}
    for wrong, status in (
        ({"page": 3, "x": 0.1, "y": 0.1}, "wrong_place"), ({"x": 0.1, "y": 0.1}, "wrong_place"),
        ({"page": 1, "x": 1.2, "y": 0.1}, "invalid"), ({"page": 1, "x": 0.5}, "invalid"),
        ({"seconds": 4}, "wrong_place"), ({"scene": "nope"}, "wrong_place"),
    ):  # fmt: skip
        r = studio.reviewer("POST", path, json={**base, "anchor": wrong})
        assert code(r) == (422, status), wrong


def test_pins_on_a_storyboard_a_film_and_a_live_build(studio: Studio) -> None:
    def shared(item: str, **body: object) -> str:
        build = studio.build(item, **body)
        ok(studio.pm("POST", f"/api/builds/{build}/share"), 204)
        return build

    item = studio.project()["deliverables"][0]["id"]
    clip = {"upload_id": studio.upload(studio.media, "video", "f.mp4", movie()), "title": "Film"}
    film = ok(studio.media("POST", "/api/videos", json=clip), 201)["id"]
    zipped = studio.upload(studio.media, "package", "p.zip", scorm("One"))
    body = {"upload_id": zipped, "title": "Pack"}
    package = ok(studio.media("POST", "/api/courseware", json=body), 201)["id"]
    run_jobs(studio.org)

    def check(build: str, right: dict[str, object], *wrong: dict[str, object]) -> None:
        pin(studio, build, anchor=right)
        seen = ok(studio.reviewer("GET", f"/api/client/builds/{build}"))["pins"]
        kept = [{k: v for k, v in x["anchor"].items() if v is not None} for x in seen]
        assert right in kept
        for place in wrong:
            sent = {"category": "design", "body": "x", "anchor": place}
            r = studio.reviewer("POST", f"/api/client/builds/{build}/comments", json=sent)
            assert code(r) == (422, "wrong_place"), place

    board = shared(item, kind="storyboard", scenes=[{"title": "One", "screen": "Text"}])
    scene = ok(studio.reviewer("GET", f"/api/client/builds/{board}"))["scenes"][0]["key"]
    check(board, {"scene": scene}, {"scene": "nope"}, {"seconds": 1})
    on_film = shared(item, kind="video", target_id=film)
    check(on_film, {"seconds": 2.5, "x": 0.4, "y": 0.2}, {"seconds": 5000})
    live = shared(item, kind="live", target_id=package)
    check(live, {"scene": "Screen 3, the menu"}, {"page": 1}, {"seconds": 4})


def test_a_broken_pdf_fails_with_a_reason(studio: Studio) -> None:
    p = studio.project()
    item = p["deliverables"][0]
    upload = studio.upload(studio.author, "review", "deck.pdf", b"%PDF-1.7 nothing else")
    build = studio.build(item["id"], kind="pdf", target_id=upload)
    listed = ok(studio.pm("GET", f"/api/deliverables/{item['id']}/builds"))
    assert (listed[0]["status"], listed[0]["reason"]) == ("failed", "damaged_file")
    assert code(studio.pm("POST", f"/api/builds/{build}/share")) == (409, "not_ready")


def test_comments_go_from_open_to_resolved_to_verified(studio: Studio) -> None:
    p = studio.project()
    studio.forward(p, "Storyboard")
    item = studio.item(p)
    studio.do_tasks(item)
    build = studio.storyboard(item["id"])
    made = pin(studio, build)
    studio.decide(build)
    assert studio.item(p)["blockers"] == ["comments_open"]
    path = f"/api/pins/{made}/state"

    def to(who: object, state: str, version: int) -> tuple[int, str | None]:
        r = who("PUT", path, json={"state": state, "row_version": version})  # type: ignore[operator]
        return r.status_code, r.json().get("code") if r.content else None

    assert to(studio.reviewer, "resolved", 1)[0] == 403
    assert to(studio.author, "verified", 1) == (409, "not_resolved")
    assert to(studio.author, "resolved", 1)[0] == 204
    assert to(studio.author, "verified", 2) == (403, "own_work")
    assert to(studio.pm, "verified", 2) == (403, "own_work")  # the client raised it
    # It stays in view on the next build until the client says it is solved.
    second = studio.storyboard(item["id"], "Corrected")
    seen = ok(studio.reviewer("GET", f"/api/client/builds/{second}"))["pins"]
    assert [(x["build"], x["state"], x["may_verify"]) for x in seen] == [
        (ok(studio.pm("GET", f"/api/builds/{build}"))["number"], "resolved", True)
    ]
    assert to(studio.reviewer, "open", 2)[0] == 204
    assert to(studio.author, "resolved", 3)[0] == 204
    assert to(studio.reviewer, "verified", 4)[0] == 204
    assert ok(studio.reviewer("GET", f"/api/client/builds/{second}"))["pins"] == []


# ---------------------------------------------------------------------------- change requests


def changes(studio: Studio, project: str) -> dict[str, object]:
    return ok(studio.pm("GET", f"/api/projects/{project}/changes"))["changes"][0]  # type: ignore[no-any-return]


def retain(studio: Studio, p: dict[str, object], hours: int) -> None:
    now = studio.look(str(p["id"]))
    keys = (
        "title", "goal", "audience", "launch_on", "state", "manager_ref", "timezone", "workdays",
        "day_starts", "day_ends", "holidays", "row_version",
    )  # fmt: skip
    body = {k: now[k] for k in keys} | {"retainer_hours": hours}
    ok(studio.pm("PUT", f"/api/projects/{p['id']}", json=body), 204)


def test_billable_work_waits_for_the_client(studio: Studio) -> None:
    p = studio.project()
    item = p["deliverables"][0]
    path = f"/api/projects/{p['id']}/changes"
    ask = {"title": "Add a quiz", "body": "Ten questions", "deliverable_id": item["id"]}
    made = ok(studio.reviewer("POST", path, json=ask), 201)["id"]
    base = f"/api/changes/{made}"

    def start(version: int) -> tuple[int, str | None]:
        r = studio.pm("PUT", f"{base}/state", json={"state": "started", "row_version": version})
        return r.status_code, r.json().get("code") if r.content else None

    assert start(1) == (409, "change_not_approved")
    price = {
        "billing": "billable",
        "hours": 12.5,
        "days": 3,
        "note": "Two people",
        "row_version": 1,
    }
    assert studio.reviewer("PUT", f"{base}/estimate", json=price).status_code == 403
    ok(studio.pm("PUT", f"{base}/estimate", json=price), 204)
    assert start(2) == (409, "change_not_approved")
    yes = {"accept": True, "row_version": 2}
    assert studio.pm("PUT", f"{base}/decision", json=yes).status_code == 403
    assert studio.item(p)["due_at"] == item["due_at"]  # an estimate moves nothing
    # The database refuses it as well, whatever the service would do.
    with pytest.raises(psycopg.errors.CheckViolation, match="paid_work_is_approved"):
        sql("UPDATE core.change_requests SET state = 'started' WHERE id = %s", made)
    ok(studio.reviewer("PUT", f"{base}/decision", json={**yes, "note": "Go ahead"}), 204)
    after = studio.look(p["id"])
    assert after["deliverables"][0]["due_at"] > item["due_at"]
    assert after["launch_on"] == "2031-01-15"  # Friday plus three working days
    # What the client accepted cannot be priced again.
    assert code(studio.pm("PUT", f"{base}/estimate", json={**price, "row_version": 3})) == (
        409, "already_decided",
    )  # fmt: skip
    assert start(3)[0] == 204
    ok(studio.pm("PUT", f"{base}/state", json={"state": "done", "row_version": 4}), 204)
    kinds = [e["kind"] for e in reversed(changes(studio, p["id"])["history"])]  # type: ignore[call-overload]
    assert sorted(kinds) == sorted([
        "change_asked", "change_estimated", "change_accepted", "dates_moved", "change_started",
        "change_done",
    ])  # fmt: skip
    seen = ok(studio.reviewer("GET", f"/api/client/projects/{p['id']}/changes"))
    assert len(seen["changes"][0]["history"]) == 6


def test_work_in_scope_starts_without_a_decision(studio: Studio) -> None:
    p = studio.project()
    path = f"/api/projects/{p['id']}/changes"
    made = ok(studio.pm("POST", path, json={"title": "Typo", "body": "Fix it"}), 201)["id"]
    price = {"billing": "in_scope", "hours": 0, "days": 0, "row_version": 1}
    ok(studio.pm("PUT", f"/api/changes/{made}/estimate", json=price), 204)
    ok(
        studio.pm("PUT", f"/api/changes/{made}/state", json={"state": "started", "row_version": 2}),
        204,
    )
    # A declined one never starts.
    other = ok(studio.pm("POST", path, json={"title": "Film", "body": "New"}), 201)["id"]
    price = {"billing": "billable", "hours": 80, "days": 10, "row_version": 1}
    ok(studio.pm("PUT", f"/api/changes/{other}/estimate", json=price), 204)
    no = {"accept": False, "row_version": 2}
    ok(studio.reviewer("PUT", f"/api/changes/{other}/decision", json=no), 204)
    r = studio.pm("PUT", f"/api/changes/{other}/state", json={"state": "started", "row_version": 3})
    assert code(r) == (409, "change_not_approved")


def test_the_retainer_cannot_be_overspent_even_at_the_same_moment(studio: Studio) -> None:
    p = studio.project()
    retain(studio, p, 10)
    path = f"/api/projects/{p['id']}/changes"
    ids = []
    for n in range(2):
        made = ok(studio.pm("POST", path, json={"title": f"Change {n}", "body": "x"}), 201)["id"]
        price = {"billing": "retainer", "hours": 6, "days": 0, "row_version": 1}
        ok(studio.pm("PUT", f"/api/changes/{made}/estimate", json=price), 204)
        ids.append(made)
    people = [studio.reviewer, studio.reviewer2]
    yes = {"accept": True, "row_version": 2}
    with ThreadPoolExecutor(2) as pool:
        results = list(
            pool.map(
                lambda x: x[0]("PUT", f"/api/changes/{x[1]}/decision", json=yes).status_code,
                zip(people, ids, strict=True),
            )
        )
    assert sorted(results) == [204, 409]
    found = ok(studio.pm("GET", path))["retainer"]
    assert (found["hours"], found["used"]) == (10, 6)


# ---------------------------------------------------------------------------- the release gate


def linked_course(studio: Studio) -> tuple[dict[str, object], str, str]:
    """A project whose deliverable is a course on this platform, waiting for QA."""
    p = studio.project()
    studio.forward(p, "QA and accessibility audit")
    item = studio.item(p)
    body = {"code": "DOCK-1", "title": "Dock safety", "language": "en", "track": "general"}
    course = ok(studio.author("POST", "/api/courses", json=body), 201)["id"]
    link = {"title": item["title"], "course_id": course, "row_version": item["row_version"]}
    ok(studio.pm("PUT", f"/api/deliverables/{item['id']}", json=link), 204)
    return p, str(item["id"]), str(course)


def write(studio: Studio, course: str, text: str, who: object = None) -> dict[str, object]:
    draft = ok(studio.author("GET", f"/api/courses/{course}"))["draft"]
    step = {
        "title": "Read", "required": True, "minutes": 1,
        "body": {**LESSON, "blocks": [{"type": "text", "text": text}]},
    }  # fmt: skip
    doc = {k: draft[k] for k in ("title", "description", "language", "ordered", "row_version")}
    path = f"/api/course-versions/{draft['id']}"
    ok((who or studio.author)("PUT", path, json={**doc, "steps": [step]}))  # type: ignore[operator]
    out: dict[str, object] = ok(studio.author("GET", f"/api/courses/{course}"))["draft"]
    return out


def publish(studio: Studio, draft: dict[str, object]) -> tuple[int, str | None]:
    path = f"/api/course-versions/{draft['id']}/publish"
    r = studio.author("POST", path, json={"row_version": draft["row_version"]})
    return r.status_code, r.json().get("code")


def test_publishing_waits_for_the_release_sign_off(studio: Studio) -> None:
    p, item, course = linked_course(studio)
    draft = write(studio, course, "Wear a vest.")
    assert publish(studio, draft) == (409, "release_signoff_missing")
    build = studio.build(item, kind="course", target_id=draft["id"])
    path = f"/api/builds/{build}/release"
    early = studio.qa("POST", path, json={"decision": "approved"})
    assert code(early) == (422, "checks_missing")
    found = {c["code"]: c for c in ok(studio.qa("GET", path))["checks"]}
    assert (found["tracking"]["automatic"], found["tracking"]["state"]) == (True, "pass")
    assert found["captions"]["state"] == "not_applicable"
    assert found["responsive"]["state"] is None
    own = studio.qa("PUT", f"{path}/tracking", json={"state": "pass", "evidence": "x"})
    assert code(own) == (409, "automatic_check")
    empty = studio.qa("PUT", f"{path}/responsive", json={"state": "pass", "evidence": " "})
    assert empty.status_code == 422
    studio.release(build)
    # One changed word, and the sign-off no longer counts.
    changed = write(studio, course, "Wear a red vest.")
    assert publish(studio, changed) == (409, "release_signoff_missing")
    again = studio.build(item, kind="course", target_id=changed["id"])
    studio.do_tasks(studio.item(p))
    assert studio.item(p)["blockers"] == ["release_signoff_missing"]
    assert ok(studio.qa("GET", path))["may_sign"] is False
    late = studio.qa("POST", path, json={"decision": "approved"})
    assert code(late) == (409, "build_superseded")
    studio.release(again)
    assert publish(studio, changed)[0] == 200
    ok(studio.try_move(p, "Gold"), 204)


def test_nobody_signs_off_what_they_made(studio: Studio) -> None:
    """Somebody with both roles edited the course. The build was made by someone else."""
    _, item, course = linked_course(studio)
    write(studio, course, "Wear a vest.", studio.qa2)
    draft = write(studio, course, "Wear a vest!")
    build = studio.build(item, kind="course", target_id=draft["id"])
    path = f"/api/builds/{build}/release"
    seen = ok(studio.qa2("GET", path))
    assert seen["may_sign"] is False
    r = studio.qa2("PUT", f"{path}/text", json={"state": "pass", "evidence": "Fine"})
    assert code(r) == (403, "own_work")
    studio.fill_checks(build)
    assert code(studio.qa2("POST", path, json={"decision": "approved"})) == (403, "own_work")
    assert studio.pm("POST", path, json={"decision": "approved"}).status_code == 403
    ok(studio.qa("POST", path, json={"decision": "approved"}), 204)


def test_a_failed_check_stops_the_release(studio: Studio) -> None:
    p = studio.project()
    studio.forward(p, "QA and accessibility audit")
    build = studio.item(p)["build_id"]
    studio.fill_checks(build)
    bad = {"state": "fail", "evidence": "The menu cannot be reached with the keyboard"}
    ok(studio.qa("PUT", f"/api/builds/{build}/release/keyboard", json=bad), 204)
    r = studio.qa("POST", f"/api/builds/{build}/release", json={"decision": "approved"})
    assert code(r) == (422, "checks_missing")


def test_courses_outside_a_project_are_published_as_before(studio: Studio) -> None:
    body = {"code": "FREE-1", "title": "Free", "language": "en", "track": "general"}
    course = ok(studio.author("POST", "/api/courses", json=body), 201)["id"]
    assert publish(studio, write(studio, course, "Hello"))[0] == 200
