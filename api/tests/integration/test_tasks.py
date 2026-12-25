"""Tasks with a reviewer, my tasks, workload and alerts (P7.1)."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

import psycopg
import pytest

from app.core.db import session_scope, worker_engine
from app.core.security import utcnow
from app.services.studio import tasks
from tests.studio import Studio, sql
from tests.team import audit_of, code, ok


def ref(studio: Studio, project: dict[str, Any], who: str) -> str:
    """The team member behind a client of the tests."""
    me = ok(getattr(studio, who)("GET", "/api/me"))["display_name"]
    return str(next(c["ref"] for c in studio.look(project["id"])["crew"] if c["name"] == me))


def make(studio: Studio, p: dict[str, Any], **values: Any) -> str:
    item = p["deliverables"][0]
    body = {"title": "Draw the vests", "stage_id": item["stage_id"], **values}
    made = ok(studio.pm("POST", f"/api/deliverables/{item['id']}/tasks", json=body), 201)
    return str(made["id"])


def get(studio: Studio, p: dict[str, Any], task: str, who: str = "pm") -> dict[str, Any]:
    items = ok(getattr(studio, who)("GET", f"/api/projects/{p['id']}"))["deliverables"]
    out: dict[str, Any] = next(t for t in items[0]["tasks"] if t["id"] == task)
    return out


def step(studio: Studio, p: dict[str, Any], task: str, who: str, name: str, **more: Any) -> Any:
    body = {"step": name, "row_version": get(studio, p, task)["row_version"], **more}
    return getattr(studio, who)("POST", f"/api/project-tasks/{task}/steps", json=body)


@pytest.fixture
def work(studio: Studio) -> tuple[Studio, dict[str, Any], str]:
    """A task that the author does and the project manager reviews."""
    p = studio.project()
    task = make(
        studio, p, owner_ref=ref(studio, p, "author"), reviewer_ref=ref(studio, p, "pm"),
        hours=6, priority="high",
    )  # fmt: skip
    return studio, p, task


def test_the_reviewer_finishes_the_task_and_not_its_owner(work: Any) -> None:
    studio, p, task = work
    tick = studio.author("PUT", f"/api/project-tasks/{task}/done", json={"done": True})
    assert code(tick) == (409, "needs_review")
    assert code(step(studio, p, task, "author", "finish")) == (409, "step_not_possible")
    ok(step(studio, p, task, "author", "send", progress=90), 204)
    now = get(studio, p, task, "author")
    assert (now["status"], now["progress"], now["steps"]) == ("review", 90, ["start"])
    assert code(step(studio, p, task, "author", "approve")) == (409, "not_the_reviewer")
    assert code(step(studio, p, task, "qa", "approve")) == (409, "not_the_reviewer")
    assert code(step(studio, p, task, "pm", "return")) == (422, "reason_needed")
    ok(step(studio, p, task, "pm", "return", note="The colour is wrong"), 204)
    assert get(studio, p, task)["status"] == "rework"
    ok(step(studio, p, task, "author", "send"), 204)
    ok(step(studio, p, task, "pm", "approve"), 204)
    now = get(studio, p, task)
    assert (now["status"], now["progress"], now["steps"]) == ("done", 100, ["reopen"])
    assert len(audit_of(studio.org, "task.approved")) == 1
    history = ok(studio.pm("GET", f"/api/projects/{p['id']}/history"))
    assert "The colour is wrong" in [e["note"] for e in history if e["kind"] == "task_rework"]


def test_a_second_person_is_needed_and_the_database_agrees(work: Any) -> None:
    studio, p, task = work
    author = ref(studio, p, "author")
    item = p["deliverables"][0]
    body = {"title": "x", "stage_id": item["stage_id"], "reviewer_ref": author}
    path = f"/api/deliverables/{item['id']}/tasks"
    assert studio.pm("POST", path, json={**body, "owner_ref": author}).status_code == 422
    assert studio.pm("POST", path, json=body).status_code == 422
    for change in (
        "reviewer_ref = owner_ref",
        "done_at = now(), done_by_ref = owner_ref",
        "owner_ref = NULL",
        "state = 'review', reviewer_ref = NULL",
    ):
        with pytest.raises(psycopg.errors.CheckViolation):
            sql(f"UPDATE core.project_tasks SET {change} WHERE id = %s", task)


def test_a_new_owner_takes_the_task_out_of_review(work: Any) -> None:
    studio, p, task = work
    ok(step(studio, p, task, "author", "send"), 204)
    now = get(studio, p, task)
    keep = ("title", "stage_id", "required", "reviewer_ref", "priority", "hours", "row_version")
    body = {**{k: now[k] for k in keep}, "owner_ref": ref(studio, p, "qa")}
    ok(studio.pm("PUT", f"/api/project-tasks/{task}", json=body), 204)
    assert get(studio, p, task)["state"] == "doing"
    stale = studio.pm("PUT", f"/api/project-tasks/{task}", json=body)
    assert code(stale) == (409, "stale")


def test_the_list_shows_what_is_mine_and_the_workload(work: Any) -> None:
    studio, p, task = work
    late = make(studio, p, title="Late", owner_ref=ref(studio, p, "author"), due_on="2020-01-02")
    mine = ok(studio.author("GET", "/api/project-tasks"))
    assert {t["id"] for t in mine["tasks"] if t["mine"]} == {task, late}
    assert mine["tasks"][0]["id"] == late  # the first due date first
    assert mine["people"] == []  # the workload of others is for project managers
    seen = ok(studio.pm("GET", "/api/project-tasks"))
    assert not any(t["mine"] for t in seen["tasks"])
    name = ok(studio.author("GET", "/api/me"))["display_name"]
    load = next(x for x in seen["people"] if x["name"] == name)
    assert (load["open"], load["overdue"], load["hours"], load["unestimated"]) == (2, 1, 6.0, 1)
    ok(step(studio, p, task, "author", "send"), 204)
    seen = ok(studio.pm("GET", "/api/project-tasks"))
    assert [t["id"] for t in seen["tasks"] if t["mine"]] == [task]  # waits for my review
    assert studio.reviewer("GET", "/api/project-tasks").status_code == 403


def test_tasks_of_another_client_are_out_of_reach(work: Any, client: Any) -> None:
    studio, p, task = work
    other = Studio(client)
    assert ok(other.pm("GET", "/api/project-tasks"))["tasks"] == []
    ok(step(studio, p, task, "author", "hold"), 204)
    body = {"step": "start", "row_version": 1}
    path = f"/api/project-tasks/{task}/steps"
    assert other.pm("POST", path, json=body).status_code == 404


def mails(org: str, template: str) -> int:
    [(n,)] = sql(
        "SELECT count(*) FROM core.mail_messages WHERE tenant_id = %s AND template = %s",
        org, template,
    )  # fmt: skip
    return int(n)


def remind(org: str, at: datetime) -> int:
    with session_scope(org, worker_engine()) as db:
        return tasks.remind(db, at)


def test_alerts_go_out_once_and_again_after_a_new_date(work: Any) -> None:
    studio, p, _ = work
    sql(
        "UPDATE core.users SET email = id || '@example.test' WHERE id IN"
        " (SELECT user_id FROM core.staff_assignments WHERE client_id = %s)",
        studio.org,
    )
    noon = utcnow().replace(hour=6, minute=30)  # in India
    due: date = (noon + timedelta(days=30)).date()
    task = make(studio, p, owner_ref=ref(studio, p, "author"), due_on=due.isoformat())
    manager = ref(studio, p, "pm")
    sql("UPDATE core.projects SET manager_ref = %s WHERE id = %s", manager, p["id"])
    before = get(studio, p, task)["row_version"]
    assert remind(studio.org, noon) == 0
    assert remind(studio.org, (noon + timedelta(days=30)).replace(hour=20)) == 0  # at night
    assert remind(studio.org, noon + timedelta(days=30)) == 1
    assert remind(studio.org, noon + timedelta(days=30, hours=1)) == 0
    assert remind(studio.org, noon + timedelta(days=31)) == 2  # the owner and the manager
    assert remind(studio.org, noon + timedelta(days=32)) == 0
    assert (mails(studio.org, "tasks_soon"), mails(studio.org, "tasks_late")) == (1, 2)
    now = get(studio, p, task)
    assert now["row_version"] == before  # an alert is not a change
    keep = ("title", "stage_id", "required", "owner_ref", "row_version")
    body = {**{k: now[k] for k in keep}, "due_on": (due + timedelta(days=30)).isoformat()}
    ok(studio.pm("PUT", f"/api/project-tasks/{task}", json=body), 204)
    assert remind(studio.org, noon + timedelta(days=61)) == 2
