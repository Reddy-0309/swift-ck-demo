"""P8.3: test addresses, test runs, defects, and what they stop at the release."""

from __future__ import annotations

import io
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import psycopg
import pytest
from PIL import Image

from tests.conftest import Client, make_org, make_user
from tests.integration.test_assets import mails
from tests.integration.test_lifecycle import session
from tests.studio import Studio, sql
from tests.team import audit_of, code, ok

APP = [{"title": "Parcel app", "kind": "application"}]
CASE = {"title": "Send a report", "steps": "1. Open the form\n2. Send it", "expected": "Sent"}
BUG = {"title": "The button does nothing", "body": "Tapped it twice", "severity": "major"}


def png() -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (40, 40), (200, 40, 40)).save(out, "PNG")
    return out.getvalue()


class Bench:
    """A deliverable under test. ``app``: with a test address, and otherwise a storyboard."""

    def __init__(self, studio: Studio, *, app: bool = False) -> None:
        self.studio, self.app, self.count = studio, app, 0
        self.project = studio.project(**({"deliverables": APP} if app else {}))
        self.item = studio.item(self.project)["id"]

    def build(self, who: Client | None = None, **body: Any) -> str:
        self.count += 1
        if not self.app:
            scene = {"title": "x", "screen": f"Build {self.count}"}
            return self.studio.build(self.item, who, kind="storyboard", scenes=[scene])
        new = {"kind": "app", "address": "https://test.example.com/app"}
        return self.studio.build(self.item, who, **{**new, "version": f"1.{self.count}", **body})

    def case(self, **change: Any) -> str:
        path = f"/api/deliverables/{self.item}/test-cases"
        return str(ok(self.studio.qa("POST", path, json={**CASE, **change}), 201)["id"])

    def start(self, build: str, who: Client | None = None) -> Any:
        body = {"device": "Phone, 360 px"}
        return (who or self.studio.qa)("POST", f"/api/builds/{build}/test-runs", json=body)

    def record(self, run: str, case: str, outcome: str = "passed", **body: Any) -> Any:
        path = f"/api/test-runs/{run}/results/{case}"
        return self.studio.qa("PUT", path, json={"outcome": outcome, **body})

    def finish(self, run: str) -> Any:
        return self.studio.qa("POST", f"/api/test-runs/{run}/finish")

    def tested(self, build: str, *cases: str) -> None:
        run = ok(self.start(build), 201)["id"]
        for c in cases:
            ok(self.record(run, c), 204)
        ok(self.finish(run), 204)

    def report(self, build: str, who: Client | None = None, **change: Any) -> str:
        path = f"/api/builds/{build}/defects"
        return str(ok((who or self.studio.qa)("POST", path, json={**BUG, **change}), 201)["id"])

    def look(self, defect: str, who: Client | None = None) -> dict[str, Any]:
        return dict(ok((who or self.studio.qa)("GET", f"/api/defects/{defect}")))

    def step(self, defect: str, step: str, who: Client | None = None, note: str = "") -> Any:
        version = self.look(defect)["row_version"]
        body = {"step": step, "note": note, "row_version": version}
        return (who or self.studio.qa)("POST", f"/api/defects/{defect}/steps", json=body)

    def grade(self, defect: str, severity: str, who: Client | None = None, note: str = "") -> Any:
        version = self.look(defect)["row_version"]
        body = {"severity": severity, "note": note, "row_version": version}
        return (who or self.studio.qa)("PUT", f"/api/defects/{defect}/severity", json=body)

    def overview(self, who: Client | None = None) -> dict[str, Any]:
        path = f"/api/deliverables/{self.item}/quality"
        return dict(ok((who or self.studio.qa)("GET", path)))

    def checks(self, build: str) -> dict[str, Any]:
        found = ok(self.studio.qa("GET", f"/api/builds/{build}/release"))["checks"]
        return {c["code"]: c for c in found}


@pytest.fixture
def studio(client) -> Studio:
    return Studio(client)


@pytest.fixture
def bench(studio) -> Bench:
    return Bench(studio)


# ---------------------------------------------------------------------------- test addresses


@pytest.mark.parametrize(
    "address",
    [
        "http://test.example.com",
        "https://name:word@test.example.com",
        "https://test.example.com/?token=abc",
        "https://test.example.com/#token",
        "https://",
        "javascript:alert(1)",
        "https://test.example.com/a b",
        "https://test.example.com\\@evil.example",
    ],
)
def test_an_address_that_could_let_somebody_in_is_refused(studio, address) -> None:
    bench = Bench(studio, app=True)
    body = {"kind": "app", "address": address, "version": "1"}
    assert (
        studio.author("POST", f"/api/deliverables/{bench.item}/builds", json=body).status_code
        == 422
    )


def test_an_application_is_reviewed_at_its_address(studio) -> None:
    bench = Bench(studio, app=True)
    first = bench.build()
    seen = ok(studio.author("GET", f"/api/builds/{first}"))
    assert (seen["address"], seen["version"]) == ("https://test.example.com/app", "1.1")
    ok(studio.pm("POST", f"/api/builds/{first}/share"), 204)
    assert ok(studio.reviewer("GET", f"/api/client/builds/{first}"))["version"] == "1.1"
    path = f"/api/deliverables/{bench.item}/builds"
    same = {"kind": "app", "address": "https://other.example.com", "version": "1.1"}
    assert code(studio.author("POST", path, json=same)) == (409, "version_used")
    # There is no picture to point at, only the application as a whole.
    pin = {"category": "design", "anchor": {"x": 0.5, "y": 0.5}, "body": "x"}
    path = f"/api/client/builds/{first}/comments"
    assert code(studio.reviewer("POST", path, json=pin)) == (422, "wrong_place")
    ok(studio.reviewer("POST", path, json={**pin, "anchor": {}}), 201)
    with pytest.raises(psycopg.errors.CheckViolation, match="finished build"):
        sql("UPDATE core.builds SET address = 'https://x.example' WHERE id = %s", first)


def test_only_an_application_has_an_address(bench, studio) -> None:
    body = {"kind": "app", "address": "https://test.example.com", "version": "1"}
    path = f"/api/deliverables/{bench.item}/builds"
    assert code(studio.author("POST", path, json=body)) == (409, "not_an_application")
    mixed = {"kind": "storyboard", "scenes": [{"title": "x", "screen": "x"}], "version": "1"}
    assert studio.author("POST", path, json=mixed).status_code == 422


def test_whoever_made_the_application_cannot_check_it(studio) -> None:
    bench = Bench(studio, app=True)
    bench.case()
    crew = ok(studio.pm("GET", f"/api/projects/{bench.project['id']}"))["crew"]
    me = ok(studio.qa("GET", "/api/me"))["display_name"]
    ref = next(c["ref"] for c in crew if c["name"] == me)
    build = bench.build(made_with=[ref])
    assert bench.overview()["run_blocked"] == "own_work"
    assert code(bench.start(build)) == (403, "own_work")
    ok(bench.start(build, studio.qa2), 201)


# ---------------------------------------------------------------------------- test runs


def test_a_run_covers_every_case_and_then_never_changes(bench, studio) -> None:
    build, cases = bench.build(), [bench.case(), bench.case(title="Offline")]
    run = ok(bench.start(build), 201)["id"]
    assert code(bench.start(build)) == (409, "run_open")
    ok(bench.record(run, cases[0]), 204)
    assert code(bench.finish(run)) == (409, "results_missing")
    assert bench.record(run, cases[1], "blocked").status_code == 422  # says why
    ok(bench.record(run, cases[1], "blocked", note="No test account"), 204)
    path = f"/api/test-runs/{run}/results/{cases[1]}"
    r = studio.qa2("PUT", path, json={"outcome": "passed"})
    assert code(r) == (403, "not_your_run")
    ok(bench.finish(run), 204)
    assert code(bench.record(run, cases[1])) == (409, "run_finished")
    assert code(bench.finish(run)) == (409, "run_finished")
    [listed] = bench.overview()["runs"]
    assert [listed[k] for k in ("build", "passed", "failed", "blocked")] == [1, 1, 0, 1]
    assert audit_of(studio.org, "tests.finished")
    with pytest.raises(psycopg.errors.CheckViolation, match="not possible"):
        sql("UPDATE core.test_results SET outcome = 'passed' WHERE run_id = %s", run)
    with pytest.raises(psycopg.errors.CheckViolation, match="not possible"):
        sql("UPDATE core.test_runs SET finished_at = NULL WHERE id = %s", run)


def test_new_words_need_a_new_result(bench, studio) -> None:
    build, case = bench.build(), bench.case()
    bench.tested(build, case)
    [seen] = bench.overview()["cases"]
    assert seen["last"]["outcome"] == "passed"
    path = f"/api/test-cases/{case}"
    same = {**CASE, "row_version": seen["row_version"]}
    ok(studio.qa("PUT", path, json=same), 204)
    assert bench.overview()["cases"][0]["last"]  # nothing changed
    ok(studio.qa("PUT", path, json={**same, "expected": "Sent, with a number"}), 204)
    assert code(studio.qa("PUT", path, json=same)) == (409, "stale")
    assert bench.overview()["cases"][0]["last"] is None
    assert bench.checks(build)["tests"]["state"] == "fail"
    # The finished run still shows what was tested on that day.
    run = bench.overview()["runs"][0]["id"]
    assert ok(studio.qa("GET", f"/api/test-runs/{run}"))["cases"][0]["expected"] == "Sent"
    with pytest.raises(psycopg.errors.CheckViolation, match="new revision"):
        sql("UPDATE core.test_cases SET title = 'x' WHERE id = %s", case)


def test_a_case_that_changes_during_a_run_is_done_again(bench, studio) -> None:
    build, case = bench.build(), bench.case()
    run = ok(bench.start(build), 201)["id"]
    ok(bench.record(run, case), 204)
    ok(
        studio.qa2("PUT", f"/api/test-cases/{case}", json={**CASE, "steps": "y", "row_version": 1}),
        204,
    )
    assert code(bench.finish(run)) == (409, "results_missing")
    assert ok(studio.qa("GET", f"/api/test-runs/{run}"))["cases"][0]["result"] is None
    ok(bench.record(run, case), 204)
    ok(bench.finish(run), 204)


def test_a_retired_case_is_no_longer_asked_for(bench, studio) -> None:
    build, first, second = bench.build(), bench.case(), bench.case()
    ok(studio.qa("DELETE", f"/api/test-cases/{second}?row_version=1"), 204)
    bench.tested(build, first)
    assert bench.checks(build)["tests"]["evidence"] == "1 of 1 test cases passed on this build"
    third = bench.case()
    assert [c["number"] for c in bench.overview()["cases"]] == [1, 3], third


def test_nobody_tests_an_old_build_or_their_own(bench, studio) -> None:
    old = bench.build()
    assert code(bench.start(old)) == (409, "no_cases")
    bench.case()
    new = bench.build(studio.qa2)
    assert code(bench.start(old)) == (409, "build_superseded")
    assert code(bench.start(new, studio.qa2)) == (403, "own_work")
    assert (
        studio.author("POST", f"/api/builds/{new}/test-runs", json={"device": "x"}).status_code
        == 403
    )
    [[maker]] = sql("SELECT created_by_ref FROM core.builds WHERE id = %s", new)
    with pytest.raises(psycopg.errors.CheckViolation, match="not possible"):
        sql(
            "INSERT INTO core.test_runs (id, tenant_id, build_id, device, by_ref, started_at)"
            " VALUES (gen_random_uuid(), %s, %s, 'x', %s, now())",
            studio.org, new, maker,
        )  # fmt: skip


def test_two_starts_at_once_give_one_run(bench) -> None:
    build = bench.build()
    bench.case()
    with ThreadPoolExecutor(2) as pool:
        done = sorted(pool.map(lambda _: bench.start(build).status_code, range(2)))
    assert done == [201, 409]


def test_a_failure_brings_a_defect(bench, studio) -> None:
    build, cases = bench.build(), [bench.case(), bench.case()]
    run = ok(bench.start(build), 201)["id"]
    assert bench.record(run, cases[0], "failed", note="Nothing").status_code == 422
    ok(bench.record(run, cases[0], "failed", note="Nothing", defect=BUG), 204)
    [defect] = bench.overview()["defects"]
    ok(bench.record(run, cases[1], "failed", note="Same", defect_id=defect["id"]), 204)
    ok(bench.finish(run), 204)
    assert len(bench.overview()["defects"]) == 1
    seen = ok(studio.qa("GET", f"/api/test-runs/{run}"))["cases"]
    assert [c["result"]["defect"] for c in seen] == [defect["code"]] * 2
    # The tests are complete. What failed stops the release as a defect.
    checks = bench.checks(build)
    assert checks["tests"]["state"] == "pass"
    assert checks["defects"]["state"] == "fail"
    assert defect["code"] in checks["defects"]["evidence"]


def test_a_failure_opens_a_defect_that_was_said_to_be_fixed(bench, studio) -> None:
    case, defect = bench.case(), bench.report(bench.build())
    ok(bench.step(defect, "fixed", studio.author), 204)
    second = bench.build()
    run = ok(bench.start(second), 201)["id"]
    ok(bench.record(run, case, "failed", note="Still", defect_id=defect), 204)
    seen = bench.look(defect)
    assert (seen["state"], seen["seen_build"]) == ("open", 2)
    assert seen["entries"][-1]["kind"] == "seen_again"


# ---------------------------------------------------------------------------- defects


def test_a_defect_is_closed_by_somebody_else_on_a_newer_build(bench, studio) -> None:
    first = bench.build()
    defect = bench.report(first)
    assert bench.look(defect)["code"] == f"{studio.org.upper()}-D0001"
    ok(bench.step(defect, "fixed", studio.author, "Wrong handler"), 204)
    assert bench.look(defect)["retest_blocked"] == "no_new_build"
    assert code(bench.step(defect, "retested")) == (409, "no_new_build")
    bench.build(studio.qa2)
    assert code(bench.step(defect, "retested", studio.qa2)) == (403, "own_work")
    assert bench.step(defect, "retested", studio.author).status_code == 403
    assert "retested" in bench.look(defect)["steps"]
    ok(bench.step(defect, "retested"), 204)
    seen = bench.look(defect)
    assert (seen["state"], seen["closed_as"]) == ("closed", "retested")
    assert [e["kind"] for e in seen["entries"]] == ["reported", "fixed", "retested"]
    assert seen["steps"] == ["reopened"]
    for action in ("defect.reported", "defect.fixed", "defect.closed"):
        [entry] = audit_of(studio.org, action)
        assert "handler" not in str(entry)


def test_whoever_fixed_it_does_not_close_it(bench) -> None:
    defect = bench.report(bench.build())
    ok(bench.step(defect, "fixed"), 204)
    bench.build()
    assert code(bench.step(defect, "retested")) == (403, "own_work")
    assert code(bench.step(defect, "not_a_defect", note="x")) == (403, "own_work")
    assert bench.look(defect)["retest_blocked"] == "own_work"


def test_the_database_refuses_a_shortcut(bench, studio) -> None:
    first = bench.build()
    defect = bench.report(first)
    close = (
        "UPDATE core.defects SET state = 'closed', closed_as = %s, closed_by_ref = %s,"
        " closed_build_id = %s, fixed_by_ref = %s WHERE id = %s"
    )
    [[maker]] = sql("SELECT created_by_ref FROM core.builds WHERE id = %s", first)
    for how, by, fixer in (("retested", "a", "b"), ("not_a_defect", maker, None)):
        with pytest.raises(psycopg.errors.CheckViolation, match="nobody may close"):
            sql(close, how, by, first, fixer, defect)
    with pytest.raises(psycopg.errors.CheckViolation, match="second_person"):
        sql(close, "not_a_defect", "a", first, "a", defect)


def test_a_retest_that_fails_opens_it_again(bench, studio) -> None:
    defect = bench.report(bench.build())
    ok(bench.step(defect, "fixed", studio.author), 204)
    bench.build()
    assert code(bench.step(defect, "reopened")) == (422, "reason_needed")
    ok(bench.step(defect, "reopened", note="Still there"), 204)
    seen = bench.look(defect)
    assert (seen["state"], seen["seen_build"], seen["build"]) == ("open", 2, 1)
    # The same build cannot be the proof.
    ok(bench.step(defect, "fixed", studio.author), 204)
    assert code(bench.step(defect, "retested")) == (409, "no_new_build")


def test_only_qa_makes_a_defect_smaller(bench, studio) -> None:
    defect = bench.report(bench.build())
    assert bench.grade(defect, "minor", studio.author, "Tiny").status_code == 403
    assert code(bench.grade(defect, "minor")) == (422, "reason_needed")
    ok(bench.grade(defect, "minor", note="There is another button"), 204)
    ok(bench.grade(defect, "critical", studio.author), 204)
    bench.build(studio.qa2)
    assert code(bench.grade(defect, "trivial", studio.qa2, "x")) == (403, "own_work")
    assert bench.step(defect, "not_a_defect", studio.author, "x").status_code == 403
    assert code(bench.step(defect, "not_a_defect", studio.qa2, "x")) == (403, "own_work")
    ok(bench.step(defect, "not_a_defect", note="As agreed with the client"), 204)
    assert code(bench.grade(defect, "major")) == (409, "step_not_possible")
    ok(bench.step(defect, "reopened", studio.author, "It is one"), 204)


def test_two_people_at_once(bench, studio) -> None:
    defect = bench.report(bench.build())
    body = {"step": "fixed", "row_version": 1}
    path = f"/api/defects/{defect}/steps"
    ok(studio.author("POST", path, json=body), 204)
    assert code(studio.pm("POST", path, json=body)) == (409, "stale")


def test_pictures_are_the_reporters_own(bench, studio) -> None:
    build = bench.build()
    picture = studio.upload(studio.qa, "defect", "screen.png", png())
    defect = bench.report(build, picture_ids=[picture])
    [url] = bench.look(defect, studio.author)["pictures"]
    assert "quarantine" not in url
    path = f"/api/builds/{build}/defects"
    theirs = {**BUG, "picture_ids": [picture]}
    assert studio.author("POST", path, json=theirs).status_code == 404
    evidence = studio.upload(studio.qa, "review", "screen.png", png())
    r = studio.qa("POST", path, json={**BUG, "picture_ids": [evidence]})
    assert code(r) == (409, "upload_not_ready")
    assert studio.qa("POST", path, json={**BUG, "picture_ids": [picture] * 6}).status_code == 422


def test_a_defect_becomes_a_task(bench, studio) -> None:
    defect = bench.report(bench.build())
    plan = {"due_on": "2030-05-02", "row_version": 1}
    path = f"/api/defects/{defect}/task"
    assert studio.qa("POST", path, json=plan).status_code == 403
    ok(studio.pm("POST", path, json=plan), 204)
    seen = bench.look(defect, studio.pm)
    assert seen["task"]["title"].endswith("The button does nothing")
    assert code(studio.pm("POST", path, json={**plan, "row_version": 2})) == (
        409,
        "step_not_possible",
    )
    task = next(t for t in studio.item(bench.project)["tasks"] if t["title"].startswith("Fix "))
    assert (task["priority"], task["required"]) == ("high", True)
    ok(studio.pm("DELETE", f"/api/project-tasks/{task['id']}"), 204)
    assert bench.look(defect)["task"] is None


def test_who_hears_of_it(bench, studio) -> None:
    ok(studio.qa("GET", "/api/me"))  # the address below needs QA to exist
    sql(
        "UPDATE core.users SET email = id || '@example.test' WHERE id IN"
        " (SELECT user_id FROM core.staff_assignments WHERE client_id = %s)",
        studio.org,
    )
    build = bench.build()
    defect = bench.report(build, severity="critical")
    bench.report(build, severity="trivial")
    assert mails(studio.org, "defect_serious") == 1
    ok(bench.step(defect, "fixed", studio.author), 204)
    assert mails(studio.org, "defect_fixed") == 1


# ---------------------------------------------------------------------------- the release


def test_a_serious_defect_stops_the_release_until_it_is_retested(studio) -> None:
    bench = Bench(studio, app=True)
    p = bench.project
    studio.forward(p, "QA and accessibility audit")
    studio.do_tasks(studio.item(p))
    first = bench.build()
    assert bench.checks(first)["tests"]["evidence"] == "There are no test cases yet"
    case = bench.case()
    bench.tested(first, case)
    minor, major = bench.report(first, severity="minor"), bench.report(first)
    studio.fill_checks(first)
    path = f"/api/builds/{first}/release"
    assert code(studio.qa("POST", path, json={"decision": "approved"})) == (422, "checks_missing")
    ok(bench.step(major, "fixed", studio.author), 204)
    # Said to be fixed is not enough.
    assert bench.checks(first)["defects"]["state"] == "fail"

    second = bench.build()
    assert bench.checks(second)["tests"]["state"] == "fail"  # tested again on every build
    bench.tested(second, case)
    ok(bench.step(major, "retested"), 204)
    seen = bench.checks(second)["defects"]
    assert seen["state"] == "pass"
    assert f"{bench.look(minor)['code']} (minor)" in seen["evidence"]
    studio.release(second)
    assert studio.item(p)["blockers"] == []

    # Found after the sign-off, it still counts.
    late = bench.report(second, severity="critical")
    assert studio.item(p)["blockers"] == ["defects_open"]
    assert code(studio.try_move(p, "Gold")) == (409, "defects_open")
    ok(bench.step(late, "not_a_defect", note="The test account was locked"), 204)
    ok(studio.try_move(p, "Gold"), 204)


def test_an_application_is_not_released_from_a_drawing(studio) -> None:
    bench = Bench(studio, app=True)
    bench.case()
    build = studio.build(bench.item, kind="storyboard", scenes=[{"title": "x", "screen": "x"}])
    assert bench.checks(build)["tests"]["evidence"].startswith("Only a build with a test address")


def test_tests_are_optional_for_anything_else(bench) -> None:
    build = bench.build()
    assert bench.checks(build)["tests"]["state"] == "not_applicable"
    bench.case()
    assert bench.checks(build)["tests"]["state"] == "fail"


# ---------------------------------------------------------------------------- who gets in


def test_clients_and_other_clients_get_nothing(bench, studio, client) -> None:
    build, case = bench.build(), bench.case()
    ok(studio.pm("POST", f"/api/builds/{build}/share"), 204)
    run, defect = ok(bench.start(build), 201)["id"], bench.report(build)
    reads = (
        f"/api/deliverables/{bench.item}/quality",
        f"/api/test-runs/{run}",
        f"/api/defects/{defect}",
    )
    writes: tuple[tuple[str, str, dict[str, Any]], ...] = (
        ("POST", f"/api/deliverables/{bench.item}/test-cases", CASE),
        ("PUT", f"/api/test-cases/{case}", {**CASE, "row_version": 1}),
        ("DELETE", f"/api/test-cases/{case}?row_version=1", {}),
        ("POST", f"/api/builds/{build}/test-runs", {"device": "x"}),
        ("PUT", f"/api/test-runs/{run}/results/{case}", {"outcome": "passed"}),
        ("POST", f"/api/test-runs/{run}/finish", {}),
        ("POST", f"/api/builds/{build}/defects", BUG),
        ("POST", f"/api/defects/{defect}/steps", {"step": "fixed", "row_version": 1}),
        ("PUT", f"/api/defects/{defect}/severity", {"severity": "critical", "row_version": 1}),
        ("POST", f"/api/defects/{defect}/notes", {"text": "x"}),
        ("POST", f"/api/defects/{defect}/task", {"row_version": 1}),
    )
    other = make_org()
    both = session(client, make_user("swift", "project_manager", "qa_reviewer"), other)
    for who, status in ((studio.reviewer, 403), (both, 404)):
        for path in reads:
            assert who("GET", path).status_code == status, path
        for method, path, body in writes:
            assert who(method, path, json=body).status_code == status, path
    assert bench.look(defect)["state"] == "open"


def test_a_closed_project_stays_as_it_is(bench, studio) -> None:
    build = bench.build()
    defect = bench.report(build)
    sql("UPDATE core.projects SET state = 'closed' WHERE id = %s", bench.project["id"])
    assert bench.look(defect)["steps"] == []
    assert bench.step(defect, "fixed", studio.author).status_code == 409
    assert studio.qa("POST", f"/api/builds/{build}/defects", json=BUG).status_code == 409
