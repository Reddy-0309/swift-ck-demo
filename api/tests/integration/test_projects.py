"""P5.1 intake and P5.2 production board, over HTTP."""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from app.core.security import utcnow
from app.services.studio import templates
from tests.studio import ANSWERS, Studio, sql
from tests.team import code, ok


def test_an_interrupted_form_goes_on_where_it_stopped(studio: Studio) -> None:
    brief = ok(studio.pm("POST", "/api/briefs"), 201)["id"]
    path = f"/api/briefs/{brief}"
    half = {"title": "Forklift safety", "goal": "Fewer incidents"}
    saved = ok(studio.pm("PUT", path, json={"answers": half, "row_version": 1}))
    assert {"audience", "devices", "format", "tool", "deliverables"} <= set(saved["missing"])
    refused = studio.pm("POST", f"{path}/project?row_version={saved['row_version']}")
    assert code(refused) == (422, "brief_incomplete")
    # Another project manager opens it later and carries on.
    other = studio.staff(("project_manager",))
    found = ok(other("GET", "/api/briefs"))
    assert [(b["id"], b["answers"]["title"]) for b in found] == [(brief, "Forklift safety")]
    # What is still open in the first person's browser cannot overwrite the newer answers.
    ok(other("PUT", path, json={"answers": ANSWERS, "row_version": saved["row_version"]}))
    stale = {"answers": half, "row_version": saved["row_version"]}
    assert code(studio.pm("PUT", path, json=stale)) == (409, "stale")
    now = ok(other("GET", path))
    made = ok(other("POST", f"{path}/project?row_version={now['row_version']}"), 201)
    assert studio.look(made["id"])["title"] == "Forklift safety"
    assert ok(other("GET", "/api/briefs")) == []
    again = other("POST", f"{path}/project?row_version={now['row_version']}")
    assert code(again) == (409, "brief_used")


def test_a_project_has_a_code_scope_stages_and_tasks(studio: Studio) -> None:
    first = studio.project(deliverables=[{"title": "Module 1"}, {"title": "Module 2"}])
    second = studio.project()
    assert first["code"] == f"{studio.org.upper()}-P0001"
    assert second["code"] == f"{studio.org.upper()}-P0002"
    assert [d["title"] for d in first["deliverables"]] == ["Module 1", "Module 2"]
    assert [x["title"] for x in first["stages"]] == [
        x.title for x in templates.FORMATS["course"].stages
    ]
    one, two = ({t["title"] for t in d["tasks"]} for d in first["deliverables"])
    assert "Hold the kick-off call" in one - two  # once for the project
    assert "Build all modules" in one & two
    actions = {e["action"] for e in ok(studio.sme("GET", "/api/audit?limit=100"))["items"]}
    assert "project.created" in actions


@pytest.mark.parametrize("name", templates.FORMATS)
def test_each_format_and_tool_gives_its_template(studio: Studio, name: str) -> None:
    for tool in templates.FORMATS[name].tools:
        made = studio.project(format=name, tool=tool)
        plan = templates.stages(name, tool)
        assert [(x["title"], x["gate"], x["days"]) for x in made["stages"]] == [
            (x.title, x.gate, x.days) for x in plan
        ]
        tasks = {t["title"] for t in made["deliverables"][0]["tasks"]}
        assert tasks == {t for x in plan for t in x.tasks}
        assert made["deliverables"][0]["kind"] == templates.FORMATS[name].kind


def test_a_tool_that_does_not_fit_is_refused(studio: Studio) -> None:
    brief = ok(studio.pm("POST", "/api/briefs"), 201)["id"]
    body = {"answers": {**ANSWERS, "format": "video", "tool": "rise"}, "row_version": 1}
    assert ok(studio.pm("PUT", f"/api/briefs/{brief}", json=body))["missing"] == ["tool"]


# ---------------------------------------------------------------------------- the board


def test_gates_cannot_be_skipped(studio: Studio) -> None:
    p = studio.project()
    assert code(studio.try_move(p, "Storyboard")) == (409, "stage_skipped")
    assert code(studio.try_move(p, "Published")) == (409, "stage_skipped")
    assert code(studio.try_move(p, "Content strategy")) == (409, "tasks_open")
    studio.forward(p, "Storyboard")
    studio.do_tasks(studio.item(p))
    assert code(studio.try_move(p, "Prototype")) == (409, "client_signoff_missing")
    build = studio.storyboard(studio.item(p)["id"])
    assert code(studio.try_move(p, "Prototype")) == (409, "client_signoff_missing")
    studio.decide(build)
    assert studio.item(p)["blockers"] == []
    ok(studio.try_move(p, "Prototype"), 204)
    studio.forward(p, "QA and accessibility audit")
    studio.do_tasks(studio.item(p))
    assert code(studio.try_move(p, "Gold")) == (409, "release_signoff_missing")


def test_moving_the_stages_around_does_not_skip_a_gate(studio: Studio) -> None:
    p = studio.project()
    studio.forward(p, "Alpha")
    now = studio.look(p["id"])
    path = f"/api/projects/{p['id']}/stages"

    def send(stages: list[dict[str, object]]) -> tuple[int, str | None]:
        r = studio.pm("PUT", path, json={"stages": stages, "row_version": now["row_version"]})
        return (r.status_code, r.json().get("code") if r.content else None)

    stages = now["stages"]
    qa = next(x for x in stages if x["gate"] == "release")
    assert send([x for x in stages if x is not qa]) == (422, "release_gate_needed")
    assert send([{**x, "gate": "client"} if x["title"] == "Alpha" else x for x in stages]) == (
        409, "stage_in_use",
    )  # fmt: skip
    # The audit is put behind the deliverable. It still has to be passed.
    assert send([qa, *[x for x in stages if x is not qa]])[0] == 204
    studio.do_tasks(studio.item(p))
    for t in studio.item(p)["tasks"]:
        if t["stage_id"] == qa["id"]:
            ok(studio.pm("PUT", f"/api/project-tasks/{t['id']}/done", json={"done": True}), 204)
    assert code(studio.try_move(p, "Beta")) == (409, "release_signoff_missing")


def test_going_back_needs_a_reason_and_is_remembered(studio: Studio) -> None:
    p = studio.project()
    studio.forward(p, "Prototype")
    assert code(studio.try_move(p, "Storyboard")) == (422, "reason_needed")
    ok(studio.try_move(p, "Storyboard", "The client changed the process"), 204)
    seen = ok(studio.pm("GET", f"/api/projects/{p['id']}/history"))
    assert seen[0]["kind"] == "moved"
    assert seen[0]["note"] == "The client changed the process"
    assert seen[0]["by"]


def test_dates_follow_the_projects_own_calendar(studio: Studio) -> None:
    """Every day until next week is a holiday, so two working days end after it."""
    today = utcnow().date()
    off = [str(today + timedelta(days=n)) for n in range(-1, 9)]
    p = studio.project(holidays=off, workdays=[1, 2, 3, 4, 5, 6, 7], timezone="Pacific/Auckland")
    due = datetime.fromisoformat(p["deliverables"][0]["due_at"])
    assert due.date() >= today + timedelta(days=9)


def test_overdue_and_late_are_shown(studio: Studio) -> None:
    p = studio.project(launch_on=str(utcnow().date()))
    assert p["late"] is True  # 40 working days do not fit
    assert p["deliverables"][0]["overdue"] is False
    sql(
        "UPDATE core.deliverables SET due_at = now() - interval '1 day' WHERE project_id = %s",
        p["id"],
    )
    assert studio.item(p)["overdue"] is True
    assert ok(studio.pm("GET", "/api/projects"))[0]["overdue"] == 1


def test_tasks_have_owners_from_the_team_only(studio: Studio) -> None:
    p = studio.project()
    item = p["deliverables"][0]
    task = {"title": "Order the vests", "stage_id": item["stage_id"], "due_on": "2020-01-02"}
    path = f"/api/deliverables/{item['id']}/tasks"
    stranger = "00000000-0000-0000-0000-000000000000"
    refused = studio.pm("POST", path, json={**task, "owner_ref": stranger})
    assert code(refused) == (422, "not_on_the_team")
    owner = studio.look(p["id"])["crew"][0]
    made = ok(studio.pm("POST", path, json={**task, "owner_ref": owner["ref"]}), 201)["id"]
    found = next(t for t in studio.item(p)["tasks"] if t["id"] == made)
    assert (found["owner"], found["overdue"], found["done"]) == (owner["name"], True, False)
    assert studio.author("DELETE", f"/api/project-tasks/{made}").status_code == 403
    ok(studio.author("PUT", f"/api/project-tasks/{made}/done", json={"done": True}), 204)
    ok(studio.pm("DELETE", f"/api/project-tasks/{made}"), 204)


def test_a_project_on_hold_stands_still(studio: Studio) -> None:
    p = studio.project()
    body = {
        k: p[k]
        for k in (
            "title", "goal", "audience", "launch_on", "manager_ref", "timezone", "workdays",
            "day_starts", "day_ends", "holidays", "retainer_hours", "row_version",
        )
    }  # fmt: skip
    ok(studio.pm("PUT", f"/api/projects/{p['id']}", json={**body, "state": "on_hold"}), 204)
    assert code(studio.try_move(p, "Content strategy")) == (409, "project_not_active")
    stale = studio.pm("PUT", f"/api/projects/{p['id']}", json={**body, "state": "active"})
    assert code(stale) == (409, "stale")


def test_projects_of_another_client_are_out_of_reach(studio: Studio, client) -> None:  # type: ignore[no-untyped-def]
    p = studio.project()
    item = p["deliverables"][0]
    build = studio.storyboard(item["id"])
    other = Studio(client)
    paths = [
        f"/api/projects/{p['id']}", f"/api/projects/{p['id']}/history",
        f"/api/projects/{p['id']}/changes", f"/api/deliverables/{item['id']}/builds",
        f"/api/builds/{build}", f"/api/builds/{build}/release",
    ]  # fmt: skip
    assert [other.pm("GET", x).status_code for x in paths] == [404] * len(paths)
    assert other.reviewer("GET", f"/api/client/builds/{build}").status_code == 404
    assert ok(other.pm("GET", "/api/projects")) == []
    assert ok(other.reviewer("GET", "/api/client/builds")) == []
    task = item["tasks"][0]["id"]
    assert (
        other.pm("PUT", f"/api/project-tasks/{task}/done", json={"done": True}).status_code == 404
    )


def test_everyone_who_makes_a_build_can_find_its_files(studio: Studio) -> None:
    project = studio.project()
    item = studio.item(project)
    for who in (studio.pm, studio.media, studio.author):
        ok(who("GET", "/api/videos"))
        ok(who("GET", "/api/courseware"))
    for who in (studio.qa, studio.reviewer):
        assert who("GET", "/api/videos").status_code == 403
        assert who("GET", "/api/courseware").status_code == 403
    # The designer, who knows the course, links it. QA only looks.
    body = {"title": item["title"], "row_version": item["row_version"]}
    path = f"/api/deliverables/{item['id']}"
    assert studio.qa("PUT", path, json=body).status_code == 403
    ok(studio.author("PUT", path, json=body), 204)
