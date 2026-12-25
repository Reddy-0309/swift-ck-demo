"""P8.4: messages, meetings, dependencies, files, hours, lessons and the search in past work."""

from __future__ import annotations

import csv
import io
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import httpx
import psycopg
import pytest

from tests.conftest import Client, make_org, make_user, url
from tests.integration.test_assets import mails
from tests.integration.test_lifecycle import session
from tests.integration.test_quality import png
from tests.integration.test_tasks import ref
from tests.studio import Studio, pdf, sql
from tests.team import audit_of, ok

NOTES = {"title": "Kick-off", "held_on": "2026-01-05", "notes": "We start with module 1."}
LESSON = {
    "title": "Check the voice early", "happened": "The voice was recorded twice.",
    "advice": "Let the client hear one page first.",
}  # fmt: skip


@pytest.fixture
def studio(client) -> Studio:
    return Studio(client)


@pytest.fixture
def project(studio) -> dict[str, Any]:
    return studio.project()


def code(answer: httpx.Response) -> str:
    return str(answer.json().get("code"))


def today() -> date:
    return datetime.now(UTC).astimezone(ZoneInfo("Asia/Kolkata")).date()


def new_task(studio: Studio, project: dict[str, Any], title: str, **more: Any) -> str:
    item = studio.item(project)
    body = {"title": title, "stage_id": item["stage_id"], **more}
    path = f"/api/deliverables/{item['id']}/tasks"
    return str(ok(studio.pm("POST", path, json=body), 201)["id"])


def look(studio: Studio, project: dict[str, Any], task: str) -> dict[str, Any]:
    return next(x for x in studio.item(project)["tasks"] if x["id"] == task)


def wait_for(studio: Studio, project: dict[str, Any], task: str, *needs: str) -> Any:
    body = {"needs": list(needs), "row_version": look(studio, project, task)["row_version"]}
    return studio.pm("PUT", f"/api/project-tasks/{task}/needs", json=body)


def move(studio: Studio, project: dict[str, Any], task: str, step: str, who: Any = None) -> Any:
    body = {"step": step, "row_version": look(studio, project, task)["row_version"]}
    return (who or studio.author)("POST", f"/api/project-tasks/{task}/steps", json=body)


# ---------------------------------------------------------------------------- messages


def test_what_the_team_says_never_reaches_the_client(studio, project) -> None:
    path = f"/api/projects/{project['id']}/messages"
    ok(studio.author("POST", path, json={"audience": "team", "text": "They pay late"}), 201)
    ok(studio.pm("POST", path, json={"audience": "client", "text": "Module 1 is ready"}), 201)
    mine = f"/api/client/projects/{project['id']}/messages"
    ok(studio.reviewer("POST", mine, json={"text": "Thank you"}), 201)
    seen = ok(studio.reviewer("GET", mine))
    assert [(m["text"], m["from_client"], m["mine"]) for m in seen["messages"]] == [
        ("Thank you", True, True), ("Module 1 is ready", False, False),
    ]  # fmt: skip
    assert "They pay late" not in str(seen)
    assert studio.reviewer("GET", path).status_code == 403
    assert studio.reviewer("POST", path, json={"audience": "team", "text": "x"}).status_code == 403
    team = ok(studio.qa("GET", path))["messages"]
    assert [m["text"] for m in team] == ["They pay late"]
    both = ok(studio.qa("GET", f"{path}?audience=client"))["messages"]
    assert [m["text"] for m in both] == ["Thank you", "Module 1 is ready"]


def test_a_message_never_changes_and_its_text_is_not_in_the_audit(studio, project) -> None:
    path = f"/api/projects/{project['id']}/messages"
    ok(studio.pm("POST", path, json={"audience": "client", "text": "Secret words"}), 201)
    entry = audit_of(studio.org, "message.to_client")[-1]
    assert "Secret words" not in str(entry)
    for statement in (
        "UPDATE core.project_messages SET text = 'x'",
        "UPDATE core.project_messages SET audience = 'client'",
        "DELETE FROM core.project_messages",
    ):
        assert refused(studio.org, statement), statement


def refused(org: str, statement: str, *values: object) -> bool:
    """Asked directly as the application's own database role."""
    with psycopg.connect(url("swift_app")) as c:
        c.execute("SELECT set_config('app.current_tenant', %s, true)", (org,))
        try:
            c.execute(statement, values)  # type: ignore[arg-type]
        except (psycopg.errors.InsufficientPrivilege, psycopg.errors.CheckViolation):
            return True
    return False


def test_who_gets_a_mail_and_that_it_says_nothing(studio, project) -> None:
    path = f"/api/projects/{project['id']}/messages"
    studio.author("GET", path)
    team = ok(studio.pm("GET", f"/api/projects/{project['id']}"))["crew"]
    sql(
        "UPDATE core.users SET email = id || '@example.test' WHERE id IN"
        " (SELECT user_id FROM core.staff_assignments WHERE client_id = %s)", studio.org,
    )  # fmt: skip
    ok(studio.reviewer("GET", f"/api/client/projects/{project['id']}/messages"))
    sql("UPDATE core.users SET email = id || '@example.test' WHERE tenant_id = %s", studio.org)
    all_of_them = [c["ref"] for c in team]
    body = {"audience": "team", "text": "Please look at Zebra", "tell": all_of_them}
    ok(studio.pm("POST", path, json=body), 201)
    assert mails(studio.org, "message_team") == len(all_of_them) - 1  # not to the writer
    shown = ok(studio.pm("GET", path))["messages"][0]
    assert len(shown["told"]) == len(all_of_them)
    ok(studio.pm("POST", path, json={"audience": "client", "text": "Zebra"}), 201)
    assert mails(studio.org, "message_client") == 1
    ok(
        studio.reviewer(
            "POST", f"/api/client/projects/{project['id']}/messages", json={"text": "Zebra"}
        ),
        201,
    )
    assert mails(studio.org, "message_from_client") == 1
    jobs = sql("SELECT args::text FROM procrastinate_jobs WHERE args::text LIKE %s", "%message%")
    assert "Zebra" not in str(jobs)
    # Names of the team are for the team, and only people of this team can be named.
    named = {"audience": "client", "text": "x", "tell": all_of_them}
    assert code(studio.pm("POST", path, json=named)) == "only_for_the_team"
    stranger = {"audience": "team", "text": "x", "tell": ["0" * 36]}
    assert code(studio.pm("POST", path, json=stranger)) == "not_on_the_team"


def test_many_messages_come_in_pages(studio, project) -> None:
    sql(
        "INSERT INTO core.project_messages (id, tenant_id, project_id, audience, from_client, text,"
        " told_refs, by_ref, at) SELECT gen_random_uuid(), %s, %s, 'team', false, n::text, '{}',"
        " gen_random_uuid(), now() - n * interval '1 minute' FROM generate_series(1, 60) n",
        studio.org, project["id"],
    )  # fmt: skip
    path = f"/api/projects/{project['id']}/messages"
    first = ok(studio.pm("GET", path))
    assert first["more"] and len(first["messages"]) == 50
    rest = ok(studio.pm("GET", path, params={"before": first["messages"][-1]["at"]}))
    assert not rest["more"] and [m["text"] for m in rest["messages"]] == [
        str(n) for n in range(51, 61)
    ]


# ---------------------------------------------------------------------------- meetings


def test_notes_are_shared_once_and_then_stay(studio, project) -> None:
    path = f"/api/projects/{project['id']}/meetings"
    note = ok(studio.author("POST", path, json=NOTES), 201)["id"]
    mine = f"/api/client/projects/{project['id']}/meetings"
    assert ok(studio.reviewer("GET", mine)) == []
    body = {**NOTES, "notes": "We start with module 2.", "row_version": 1}
    assert code(studio.qa("PUT", f"/api/meetings/{note}", json=body)) == "not_the_writer"
    ok(studio.pm("PUT", f"/api/meetings/{note}", json=body), 204)
    assert code(studio.author("PUT", f"/api/meetings/{note}", json=body)) == "stale"
    ok(studio.author("POST", f"/api/meetings/{note}/share?row_version=2"), 204)
    [seen] = ok(studio.reviewer("GET", mine))
    assert seen["notes"] == "We start with module 2."
    assert set(seen) == {"id", "title", "held_on", "present", "notes", "shared_at"}
    again = {**body, "row_version": 3}
    assert code(studio.author("PUT", f"/api/meetings/{note}", json=again)) == "already_shared"
    assert refused(studio.org, "UPDATE core.project_meetings SET notes = 'x'")
    assert audit_of(studio.org, "meeting.shared")
    late = {**NOTES, "held_on": str(today() + timedelta(days=1))}
    assert code(studio.author("POST", path, json=late)) == "day_not_possible"


def test_a_decision_becomes_a_task(studio, project) -> None:
    note = ok(studio.author("POST", f"/api/projects/{project['id']}/meetings", json=NOTES), 201)[
        "id"
    ]
    item = studio.item(project)
    body = {
        "title": "Ask for the logo", "stage_id": item["stage_id"], "deliverable_id": item["id"],
    }  # fmt: skip
    assert studio.author("POST", f"/api/meetings/{note}/tasks", json=body).status_code == 403
    task = ok(studio.pm("POST", f"/api/meetings/{note}/tasks", json=body), 201)["id"]
    [seen] = ok(studio.qa("GET", f"/api/projects/{project['id']}/meetings"))
    assert [(t["id"], t["done"]) for t in seen["tasks"]] == [(task, False)]
    ok(studio.author("PUT", f"/api/project-tasks/{task}/done", json={"done": True}), 204)
    [seen] = ok(studio.qa("GET", f"/api/projects/{project['id']}/meetings"))
    assert seen["tasks"][0]["done"]
    other = studio.project(title="Another")
    elsewhere = {**body, "deliverable_id": studio.item(other)["id"]}
    assert studio.pm("POST", f"/api/meetings/{note}/tasks", json=elsewhere).status_code == 404


# ---------------------------------------------------------------------------- dependencies


def test_a_task_waits_until_the_others_are_finished(studio, project) -> None:
    script, voice = (new_task(studio, project, x) for x in ("Script", "Voice"))
    ok(wait_for(studio, project, voice, script), 204)
    shown = look(studio, project, voice)
    assert (shown["needs"], shown["waits_for"], shown["steps"]) == ([script], ["Script"], ["hold"])
    for step in ("start", "finish"):
        assert code(move(studio, project, voice, step)) == "waits_for_task"
    done = studio.author("PUT", f"/api/project-tasks/{voice}/done", json={"done": True})
    assert code(done) == "waits_for_task"
    ok(move(studio, project, voice, "hold"), 204)
    ok(move(studio, project, script, "finish"), 204)
    assert look(studio, project, voice)["waits_for"] == []
    ok(move(studio, project, voice, "finish"), 204)
    # Opening the first one again does not open the second.
    ok(move(studio, project, script, "reopen"), 204)
    assert look(studio, project, voice)["done"]
    assert code(wait_for(studio, project, voice)) == "task_is_done"


def test_a_reviewer_cannot_approve_what_still_waits(studio, project) -> None:
    owner, reviewer = (ref(studio, project, x) for x in ("author", "qa"))
    script = new_task(studio, project, "Script")
    voice = new_task(studio, project, "Voice", owner_ref=owner, reviewer_ref=reviewer)
    ok(move(studio, project, voice, "start"), 204)
    ok(move(studio, project, voice, "send"), 204)
    ok(wait_for(studio, project, voice, script), 204)
    assert code(move(studio, project, voice, "approve", studio.qa)) == "waits_for_task"


def test_tasks_never_wait_in_a_circle(studio, project) -> None:
    a, b, c = (new_task(studio, project, x) for x in "ABC")
    ok(wait_for(studio, project, b, a), 204)
    ok(wait_for(studio, project, c, b), 204)
    for first, second in ((a, c), (a, a)):
        assert code(wait_for(studio, project, first, second)) == "tasks_in_a_circle"
    insert = (
        "INSERT INTO core.task_links (id, tenant_id, task_id, needs_id)"
        " VALUES (gen_random_uuid(), %s, %s, %s)"
    )
    assert refused(studio.org, insert, studio.org, a, c)
    stale = {"needs": [], "row_version": 1}
    assert code(studio.pm("PUT", f"/api/project-tasks/{c}/needs", json=stale)) == "stale"
    ok(wait_for(studio, project, c), 204)
    ok(wait_for(studio, project, a, c), 204)
    other = new_task(studio, studio.project(title="Another"), "D")
    assert wait_for(studio, project, a, other).status_code == 404
    assert refused(studio.org, insert, studio.org, a, other)
    kinds = [e["kind"] for e in ok(studio.pm("GET", f"/api/projects/{project['id']}/history"))]
    assert kinds.count("task_needs") == 4


def test_a_start_before_the_other_is_due_is_marked(studio, project) -> None:
    script = new_task(studio, project, "Script", due_on="2031-03-10")
    voice = new_task(studio, project, "Voice", starts_on="2031-03-07", due_on="2031-03-20")
    ok(wait_for(studio, project, voice, script), 204)
    assert look(studio, project, voice)["too_early"]
    ok(move(studio, project, script, "finish"), 204)
    assert not look(studio, project, voice)["too_early"]


# ---------------------------------------------------------------------------- files


def test_files_on_a_task(studio, project) -> None:
    task = new_task(studio, project, "Script")
    path = f"/api/project-tasks/{task}/files"
    upload = studio.upload(studio.author, "task", "brief.pdf", pdf())
    # Only the person who sent a file can put it somewhere.
    assert studio.qa("POST", path, json={"upload_id": upload}).status_code == 404
    file = ok(studio.author("POST", path, json={"upload_id": upload}), 201)["id"]
    twice = studio.upload(studio.author, "task", "again.pdf", pdf())
    assert studio.author("POST", path, json={"upload_id": twice}).status_code in (201, 409)
    shown = next(x for x in ok(studio.qa("GET", path)) if x["id"] == file)
    assert (shown["name"], shown["may_remove"]) == ("brief.pdf", False)
    link = ok(studio.qa("GET", f"/api/task-files/{file}"))["url"]
    got = httpx.get(link)
    assert got.content.startswith(b"%PDF-")
    assert got.headers["content-disposition"].startswith("attachment")
    assert code(studio.qa("DELETE", f"/api/task-files/{file}")) == "not_the_writer"
    assert look(studio, project, task)["files"] >= 1
    ok(studio.pm("DELETE", f"/api/task-files/{file}"), 204)
    assert file not in str(ok(studio.qa("GET", path)))
    picture = studio.upload(studio.author, "defect", "x.png", png())
    wrong = studio.author("POST", path, json={"upload_id": picture})
    assert code(wrong) == "upload_not_ready"


def test_the_same_file_is_added_once(studio, project) -> None:
    path = f"/api/project-tasks/{new_task(studio, project, 'Script')}/files"
    data = pdf()
    first, second = (studio.upload(studio.author, "task", f"{n}.pdf", data) for n in "ab")
    ok(studio.author("POST", path, json={"upload_id": first}), 201)
    again = studio.author("POST", path, json={"upload_id": second})
    assert code(again) == "file_already_there"


# ---------------------------------------------------------------------------- hours


def test_everybody_writes_only_their_own_hours(studio, project) -> None:
    task = new_task(studio, project, "Script", hours=4)
    path = f"/api/projects/{project['id']}/hours"
    month = f"{path}?month={today():%Y-%m}"
    body = {"day": str(today()), "hours": 2.5, "task_id": task, "note": "First half"}
    mine = ok(studio.author("POST", path, json=body), 201)["id"]
    ok(studio.qa("POST", path, json={**body, "hours": 1, "task_id": None}), 201)
    own = ok(studio.author("GET", month))
    assert [x["hours"] for x in own["entries"]] == [2.5]
    assert own["tasks"] is None and own["other"] is None
    # The project manager reads everything and changes nothing.
    everything = ok(studio.pm("GET", month))
    assert sorted(x["hours"] for x in everything["entries"]) == [1, 2.5]
    assert not any(x["may_change"] for x in everything["entries"])
    assert everything["other"] == 1
    spent = next(x for x in everything["tasks"] if x["task_id"] == task)
    assert (spent["estimated"], spent["spent"]) == (4, 2.5)
    for who in (studio.pm, studio.qa):
        change = who("PUT", f"/api/hours/{mine}", json={**body, "hours": 8, "row_version": 1})
        assert change.status_code == 404
        assert who("DELETE", f"/api/hours/{mine}?row_version=1").status_code == 404
    ok(studio.author("PUT", f"/api/hours/{mine}", json={**body, "hours": 3, "row_version": 1}), 204)
    removed = studio.pm("DELETE", f"/api/project-tasks/{task}")
    assert code(removed) == "task_has_hours"
    ok(studio.author("DELETE", f"/api/hours/{mine}?row_version=2"), 204)
    ok(studio.pm("DELETE", f"/api/project-tasks/{task}"), 204)


def test_a_day_has_24_hours(studio, project) -> None:
    path = f"/api/projects/{project['id']}/hours"
    other = f"/api/projects/{studio.project(title='Another')['id']}/hours"
    body = {"day": str(today()), "hours": 16}
    studio.author("GET", f"{path}?month=2026-01")
    with ThreadPoolExecutor(4) as pool:
        sent = list(
            pool.map(lambda p: studio.author("POST", p, json=body).status_code, [path, other] * 2)
        )
    assert sorted(sent) == [201, 409, 409, 409]
    for hours in (0, 24.25, 0.1, -1):
        assert studio.author("POST", path, json={**body, "hours": hours}).status_code == 422
    for days in (-1, 32):
        far = {**body, "hours": 1, "day": str(today() - timedelta(days=days))}
        assert code(studio.author("POST", path, json=far)) == "day_not_possible"


def test_closed_hours_never_change(studio, project) -> None:
    path = f"/api/projects/{project['id']}/hours"
    yesterday = str(today() - timedelta(days=1))
    body = {"day": yesterday, "hours": 2}
    mine = ok(studio.author("POST", path, json=body), 201)["id"]
    version = studio.look(project["id"])["row_version"]
    close = {"day": yesterday, "row_version": version}
    assert studio.author("POST", f"{path}/close", json=close).status_code == 403
    ok(studio.pm("POST", f"{path}/close", json=close), 204)
    assert code(studio.pm("POST", f"{path}/close", json={**close, "day": None})) == "stale"
    answers = (
        studio.author("POST", path, json=body),
        studio.author("PUT", f"/api/hours/{mine}", json={**body, "row_version": 1}),
        studio.author(
            "PUT", f"/api/hours/{mine}", json={**body, "day": str(today()), "row_version": 1}
        ),
        studio.author("DELETE", f"/api/hours/{mine}?row_version=1"),
    )
    assert [code(x) for x in answers] == ["hours_closed"] * 4
    for statement in (
        "UPDATE core.time_entries SET hours = 1",
        "UPDATE core.time_entries SET day = CURRENT_DATE + 1",
        "DELETE FROM core.time_entries",
    ):
        assert refused(studio.org, statement), statement
    again = {"day": None, "row_version": version + 1}
    ok(studio.pm("POST", f"{path}/close", json=again), 204)
    ok(studio.author("DELETE", f"/api/hours/{mine}?row_version=1"), 204)
    assert len(audit_of(studio.org, "hours.closed")) == 2


def test_the_file_of_hours_is_safe_to_open(studio, project) -> None:
    path = f"/api/projects/{project['id']}/hours"
    body = {"day": str(today()), "hours": 1.25, "note": "=1+1"}
    ok(studio.author("POST", path, json=body), 201)
    month = {"month": f"{today():%Y-%m}"}
    assert studio.author("POST", f"{path}/export", json=month).status_code == 403
    file = studio.pm("POST", f"{path}/export", json=month)
    head, line = csv.reader(io.StringIO(file.text.removeprefix("\ufeff")))
    assert head == ["day", "person", "deliverable", "task", "hours", "note"]
    assert (line[4], line[5]) == ("1.25", "'=1+1")
    assert audit_of(studio.org, "hours.exported")


# ---------------------------------------------------------------------------- lessons


def share(who: Client, lesson: str, version: int = 1) -> Any:
    body = {"nothing_of_the_client": True, "row_version": version}
    return who("POST", f"/api/lessons/{lesson}/share", json=body)


def test_a_second_person_copies_a_lesson_without_the_client(studio, project, client) -> None:
    path, word = f"/api/projects/{project['id']}/lessons", studio.org.replace("-", "")
    lesson = {**LESSON, "title": f"Voice {word}x"}
    mine = ok(studio.pm("POST", path, json=lesson), 201)["id"]
    assert code(share(studio.pm, mine)) == "own_work"
    assert share(studio.author, mine).status_code == 403
    unsure = {"nothing_of_the_client": False, "row_version": 1}
    assert studio.qa("POST", f"/api/lessons/{mine}/share", json=unsure).status_code == 422
    ok(share(studio.qa, mine), 204)
    ((columns,),) = sql(
        "SELECT to_jsonb(x)::text FROM core.shared_lessons x WHERE title = %s", lesson["title"]
    )
    assert studio.org not in columns and project["id"] not in columns and mine not in columns
    # The copy and the lesson stay as they were checked.
    body = {**lesson, "row_version": 2}
    assert code(studio.pm("PUT", f"/api/lessons/{mine}", json=body)) == "already_shared"
    assert refused(studio.org, "UPDATE core.lessons SET advice = 'x'")

    # Somebody at another client finds the copy, and not the lesson.
    other = session(client, make_user("swift", "qa_reviewer"), make_org())
    asked = {"text": lesson["title"]}
    [hit] = ok(other("POST", "/api/past-work", json=asked))["hits"]
    assert (hit["kind"], hit["project"], hit["project_id"]) == ("collection", None, None)
    kinds = [x["kind"] for x in ok(studio.qa("POST", "/api/past-work", json=asked))["hits"]]
    assert sorted(kinds) == ["collection", "lesson"]
    designer = studio.author("POST", f"/api/shared-lessons/{hit['id']}/withdraw")
    assert designer.status_code == 403
    ok(other("POST", f"/api/shared-lessons/{hit['id']}/withdraw"), 204)
    assert other("POST", f"/api/shared-lessons/{hit['id']}/withdraw").status_code == 404
    assert ok(other("POST", "/api/past-work", json=asked))["hits"] == []


def test_a_lesson_that_points_to_the_client_stays(studio, project) -> None:
    sql("UPDATE core.organisations SET name = 'Zephyr Logistics' WHERE id = %s", studio.org)
    tells = (
        "They at ZEPHYR   logistics said", "Zephyr's people", "In forklift-safety we saw",
        f"See {project['code'].lower()}",
    )  # fmt: skip
    path = f"/api/projects/{project['id']}/lessons"
    for text in tells:
        lesson = ok(studio.author("POST", path, json={**LESSON, "advice": text}), 201)["id"]
        assert code(share(studio.qa, lesson)) == "points_to_the_client", text


def test_only_the_writer_changes_a_lesson(studio, project) -> None:
    path = f"/api/projects/{project['id']}/lessons"
    mine = ok(studio.author("POST", path, json=LESSON), 201)["id"]
    body = {**LESSON, "advice": "Something else", "row_version": 1}
    assert code(studio.pm("PUT", f"/api/lessons/{mine}", json=body)) == "not_the_writer"
    assert code(studio.pm("DELETE", f"/api/lessons/{mine}?row_version=1")) == "not_the_writer"
    ok(studio.author("PUT", f"/api/lessons/{mine}", json=body), 204)
    # What was read before the change is not copied after it.
    assert code(share(studio.qa, mine, 1)) == "stale"
    ok(studio.author("DELETE", f"/api/lessons/{mine}?row_version=2"), 204)


# ---------------------------------------------------------------------------- past work


def test_past_work_finds_what_is_finished(studio, project) -> None:
    item = studio.item(project)
    scene = {"title": "Ramp", "screen": "Wear the quokka vest", "narration": "ಲಾರಿ ನಿಲ್ದಾಣ"}
    studio.build(item["id"], kind="storyboard", scenes=[scene])
    studio.build(item["id"], kind="storyboard", scenes=[scene], internal_note="Font of 100% size")

    def kinds(text: str) -> list[str]:
        found = ok(studio.author("POST", "/api/past-work", json={"text": text}))["hits"]
        return [x["kind"] for x in found if x["project_id"]]

    assert kinds("quokka") == []  # not finished yet
    sql("UPDATE core.deliverables SET finished_at = now() WHERE id = %s", item["id"])
    assert kinds("quokka") == ["storyboard"]  # the newest version, once
    assert kinds("VEST quok") == ["storyboard"]
    assert kinds("quokka banana") == []
    assert kinds("ನಿಲ್ದಾ") == ["storyboard"]
    # A sign that means "anything" to the database is only a letter here.
    assert kinds("100%") == ["storyboard"] and kinds("q%a") == [] and kinds("quokk_") == []
    # The names of the fields are not part of the text.
    assert kinds("narration") == []
    assert "deliverable" in kinds("Module")
    path = f"/api/projects/{project['id']}/meetings"
    ok(studio.author("POST", path, json={**NOTES, "notes": "a " * 200 + "wombat"}), 201)
    [hit] = ok(studio.author("POST", "/api/past-work", json={"text": "wombat"}))["hits"]
    assert hit["kind"] == "meeting" and "wombat" in hit["snippet"] and len(hit["snippet"]) < 210


# ---------------------------------------------------------------------------- who


def test_clients_and_other_clients_get_nothing(studio, project, client) -> None:
    here, task = f"/api/projects/{project['id']}", new_task(studio, project, "Script")
    note = ok(studio.pm("POST", f"{here}/meetings", json=NOTES), 201)["id"]
    lesson = ok(studio.pm("POST", f"{here}/lessons", json=LESSON), 201)["id"]
    entry = ok(studio.pm("POST", f"{here}/hours", json={"day": str(today()), "hours": 1}), 201)
    upload = studio.upload(studio.author, "task", "brief.pdf", pdf())
    files = f"/api/project-tasks/{task}/files"
    file = ok(studio.author("POST", files, json={"upload_id": upload}), 201)["id"]
    item = studio.item(project)
    v = {"row_version": 1}
    month = f"{today():%Y-%m}"
    calls: tuple[tuple[str, str, dict[str, Any] | None], ...] = (
        ("GET", f"{here}/messages", None),
        ("POST", f"{here}/messages", {"audience": "client", "text": "x"}),
        ("GET", f"{here}/meetings", None),
        ("POST", f"{here}/meetings", NOTES),
        ("PUT", f"/api/meetings/{note}", {**NOTES, **v}),
        ("POST", f"/api/meetings/{note}/share?row_version=1", None),
        ("POST", f"/api/meetings/{note}/tasks",
         {"title": "x", "stage_id": item["stage_id"], "deliverable_id": item["id"]}),
        ("PUT", f"/api/project-tasks/{task}/needs", {"needs": [], **v}),
        ("GET", files, None),
        ("POST", files, {"upload_id": upload}),
        ("GET", f"/api/task-files/{file}", None),
        ("DELETE", f"/api/task-files/{file}", None),
        ("GET", f"{here}/hours?month={month}", None),
        ("POST", f"{here}/hours", {"day": str(today()), "hours": 1}),
        ("PUT", f"/api/hours/{entry['id']}", {"day": str(today()), "hours": 1, **v}),
        ("DELETE", f"/api/hours/{entry['id']}?row_version=1", None),
        ("POST", f"{here}/hours/close", {"day": None, **v}),
        ("POST", f"{here}/hours/export", {"month": month}),
        ("GET", f"{here}/lessons", None),
        ("POST", f"{here}/lessons", LESSON),
        ("PUT", f"/api/lessons/{lesson}", {**LESSON, **v}),
        ("DELETE", f"/api/lessons/{lesson}?row_version=1", None),
        ("POST", f"/api/lessons/{lesson}/share", {"nothing_of_the_client": True, **v}),
    )  # fmt: skip
    both = session(client, make_user("swift", "project_manager", "qa_reviewer"), make_org())
    for who, status in ((studio.reviewer, 403), (both, 404)):
        for method, path, body in calls:
            got = who(method, path, **({"json": body} if body is not None else {}))
            assert got.status_code == status, (method, path, got.text)
    assert studio.reviewer("POST", "/api/past-work", json={"text": ""}).status_code == 403
    assert LESSON["title"] not in str(
        [h for h in ok(both("POST", "/api/past-work", json={"text": ""}))["hits"] if h["project"]]
    )
    stranger = Studio(client).reviewer
    for part in ("messages", "meetings"):
        path = f"/api/client/projects/{project['id']}/{part}"
        assert stranger("GET", path).status_code == 404
    write = stranger("POST", f"/api/client/projects/{project['id']}/messages", json={"text": "x"})
    assert write.status_code == 404
