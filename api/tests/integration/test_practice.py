"""P6.1 practice and readiness."""

from __future__ import annotations

from typing import Any

import psycopg
import pytest

from tests.conftest import Client
from tests.school import School, lesson
from tests.studio import sql
from tests.team import audit_of, code, ok


@pytest.fixture
def guide(school: School) -> dict[str, Any]:
    return school.publish()


def body(v: dict[str, Any]) -> dict[str, Any]:
    """Two rules on two blocks of the pump guide; independent practice is another situation."""
    blocks = {b["type"]: b["key"] for b in v["blocks"]}

    def c(key: str, to: str | None, meets: list[str], breaks: list[str]) -> dict[str, Any]:
        return {
            "key": key, "text": f"Choice {key}", "feedback": f"Secret outcome {key}", "next": to,
            "meets": meets, "breaks": breaks,
        }  # fmt: skip

    return {
        "situation": "The pump stopped.", "pass_mark": 100,
        "rules": [
            {"key": "r1", "text": "Keep the interlock", "critical": True,
             "guide_id": v["guide_id"], "block_key": blocks["prohibition"]},
            {"key": "r2", "text": "Call the supervisor", "critical": False,
             "guide_id": v["guide_id"], "block_key": blocks["escalation"]},
        ],
        "scenes": [
            {"key": "one", "text": "The lamp is red.", "hint": "Secret hint",
             "choices": [c("a", "two", ["r1"], []), c("b", "two", [], ["r1"])]},
            {"key": "two", "text": "The pressure stays high.", "hint": "",
             "choices": [c("a", None, ["r2"], []), c("b", None, [], [])]},
            {"key": "alt", "text": "The night shift left a note.", "hint": "",
             "choices": [c("a", None, ["r1", "r2"], []), c("b", None, [], ["r1"])]},
        ],
        "start": "one", "independent_start": "alt",
    }  # fmt: skip


def shown(school: School, scenario: str, who: Client | None = None) -> dict[str, Any]:
    out: dict[str, Any] = ok((who or school.author)("GET", f"/api/scenarios/{scenario}"))
    return out


def written(school: School, v: dict[str, Any], key: str = "PUMP") -> str:
    new = {"code": key, "title": "Pump trouble", "language": "en"}
    made = str(ok(school.author("POST", "/api/scenarios", json=new), 201)["id"])
    draft = shown(school, made)["open"]
    doc = {
        "title": "Pump trouble", "language": "en", "body": body(v),
        "row_version": draft["row_version"],
    }  # fmt: skip
    ok(school.author("PUT", f"/api/scenario-versions/{draft['id']}", json=doc), 204)
    return made


def published(school: School, scenario: str) -> dict[str, Any]:
    draft = shown(school, scenario)["open"]
    path = f"/api/scenario-versions/{draft['id']}"
    ok(school.author("POST", f"{path}/submit", json={"row_version": draft["row_version"]}), 204)
    seen = shown(school, scenario, school.sme)["open"]
    yes = {"approve": True, "content_hash": seen["content_hash"]}
    ok(school.sme("POST", f"{path}/decision", json=yes), 204)
    out: dict[str, Any] = shown(school, scenario)["live"]
    return out


@pytest.fixture
def scenario(school: School, guide: dict[str, Any]) -> str:
    made = written(school, guide)
    published(school, made)
    return made


def begin(who: Client, scenario: str, mode: str = "assisted") -> dict[str, Any]:
    out: dict[str, Any] = ok(
        who("POST", f"/api/practice/{scenario}/attempts", json={"mode": mode}), 201
    )
    return out


def choose(who: Client, attempt: dict[str, Any], *keys: str) -> dict[str, Any]:
    for key in keys:
        sent = {"choice": key, "after": len(attempt["said"])}
        attempt = ok(who("POST", f"/api/practice/attempts/{attempt['id']}/choice", json=sent))
    return attempt


def test_the_same_choices_give_the_same_score_for_everybody(school: School, scenario: str) -> None:
    results = []
    for _ in range(2):
        who = school.learner()
        for _ in range(2):
            got = choose(who, begin(who, scenario), "b", "a")
            results.append(
                (got["result"]["score"], got["result"]["passed"],
                 [(r["state"], r["by"]) for r in got["result"]["rules"]])
            )  # fmt: skip
    assert results == [(50, False, [("broken", 1), ("met", 2)])] * 4


def test_assisted_practice_teaches_as_it_goes(school: School, scenario: str) -> None:
    who = school.learner()
    first = begin(who, scenario)
    text = who("GET", f"/api/practice/attempts/{first['id']}").text
    assert "Secret" not in text and "meets" not in text and "breaks" not in text
    assert first["scene"]["has_hint"] and first["scene"]["hint"] is None
    hinted = ok(who("POST", f"/api/practice/attempts/{first['id']}/hint"))
    assert hinted["scene"]["hint"] == "Secret hint"
    second = choose(who, hinted, "a")
    assert second["said"][0]["feedback"] == "Secret outcome a"
    assert code(who("POST", f"/api/practice/attempts/{first['id']}/hint")) == (409, "no_hint")
    done = choose(who, second, "a")
    assert (done["state"], done["result"]["score"], done["result"]["passed"]) == (
        "finished", 100, True,
    )  # fmt: skip
    # The explanation is the approved wording itself, with the guide to open.
    cited = done["result"]["rules"][0]["guidance"]
    assert (cited["text"], cited["guide_title"]) == ("Never bypass the interlock.", "Pump restart")
    ok(who("GET", f"/api/knowledge/guides/{cited['guide']}?language=en"))
    card = ok(who("GET", "/api/practice"))[0]
    assert card["assisted"] == {"attempts": 1, "best": 100, "passed": True}
    assert card["independent"] == {"attempts": 0, "best": None, "passed": False}


def test_independent_practice_says_nothing_until_the_end(school: School, scenario: str) -> None:
    who = school.learner()
    first = begin(who, scenario, "independent")
    assert first["scene"]["text"] == "The night shift left a note."
    assert not first["scene"]["has_hint"]
    assert code(who("POST", f"/api/practice/attempts/{first['id']}/hint")) == (409, "no_hint")
    done = choose(who, first, "b")
    assert done["said"][0]["feedback"] == "Secret outcome b"
    assert (done["result"]["score"], done["result"]["passed"]) == (0, False)
    begun = begin(who, scenario, "independent")
    with pytest.raises(psycopg.errors.CheckViolation, match="independent_has_no_hints"):
        sql("UPDATE core.scenario_attempts SET hints = 1 WHERE id = %s", begun["id"])


def test_an_attempt_goes_on_and_a_double_tap_counts_once(school: School, scenario: str) -> None:
    who = school.learner()
    first = begin(who, scenario)
    assert begin(who, scenario)["id"] == first["id"]
    path = f"/api/practice/attempts/{first['id']}/choice"
    once = ok(who("POST", path, json={"choice": "a", "after": 0}))
    assert ok(who("POST", path, json={"choice": "a", "after": 0})) == once
    assert code(who("POST", path, json={"choice": "b", "after": 0})) == (409, "already_chosen")
    assert code(who("POST", path, json={"choice": "z", "after": 1})) == (422, "unknown_choice")
    choose(who, once, "a")
    assert code(who("POST", path, json={"choice": "a", "after": 2})) == (409, "attempt_over")
    with pytest.raises(psycopg.errors.CheckViolation, match="is over"):
        sql("UPDATE core.scenario_attempts SET score = 1 WHERE id = %s", first["id"])
    # Nobody else can look at it.
    other = school.learner()
    assert other("GET", f"/api/practice/attempts/{first['id']}").status_code == 404
    assert other("POST", path, json={"choice": "a", "after": 0}).status_code == 404


def test_somebody_else_approves_what_they_saw(school: School, guide: dict[str, Any]) -> None:
    made = written(school, guide)
    learner = school.learner()
    assert ok(learner("GET", "/api/practice")) == []
    draft = shown(school, made)["open"]
    assert draft["problems"] == []
    path = f"/api/scenario-versions/{draft['id']}"
    ok(school.author("POST", f"{path}/submit", json={"row_version": draft["row_version"]}), 204)
    seen = shown(school, made, school.sme)["open"]
    yes = {"approve": True, "content_hash": seen["content_hash"]}
    assert school.author("POST", f"{path}/decision", json=yes).status_code == 403
    assert code(school.sme("POST", f"{path}/decision", json={**yes, "content_hash": "x"})) == (
        409, "stale",
    )  # fmt: skip
    no = {"approve": False, "content_hash": "", "note": "Say which lamp"}
    ok(school.sme("POST", f"{path}/decision", json=no), 204)
    assert shown(school, made)["open"]["note"] == "Say which lamp"
    with pytest.raises(psycopg.errors.CheckViolation, match="four_eyes"):
        sql(
            "UPDATE core.scenario_versions SET approved_by_ref = editor_refs[1] WHERE id = %s",
            draft["id"],
        )
    live = published(school, made)
    assert live["approved_by"] == "Demo sme"
    for change in ("title = 'x'", "body = '{}'", "cited = '{}'", "state = 'draft'"):
        with pytest.raises(psycopg.errors.CheckViolation):
            sql(f"UPDATE core.scenario_versions SET {change} WHERE id = %s", live["id"])
    actions = [
        a for a in ("submitted", "returned", "published") if audit_of(school.org, f"scenario.{a}")
    ]
    assert actions == ["submitted", "returned", "published"]


def test_an_author_with_both_roles_cannot_approve_own_work(
    school: School, guide: dict[str, Any]
) -> None:
    both = school.staff(("instructional_designer", "sme"))
    school.people["author"] = both
    made = written(school, guide)
    draft = shown(school, made)["open"]
    path = f"/api/scenario-versions/{draft['id']}"
    ok(both("POST", f"{path}/submit", json={"row_version": draft["row_version"]}), 204)
    seen = shown(school, made)["open"]
    assert "decide" not in seen["actions"]
    yes = {"approve": True, "content_hash": seen["content_hash"]}
    assert code(both("POST", f"{path}/decision", json=yes)) == (403, "own_work")


def test_a_draft_with_problems_cannot_be_reviewed(school: School, guide: dict[str, Any]) -> None:
    made = written(school, guide)
    draft = shown(school, made)["open"]
    doc = body(guide)
    doc["rules"][1]["block_key"] = None
    save = {"title": "x", "language": "hi", "body": doc, "row_version": draft["row_version"]}
    path = f"/api/scenario-versions/{draft['id']}"
    ok(school.author("PUT", path, json=save), 204)
    assert code(school.author("PUT", path, json=save)) == (409, "stale")
    draft = shown(school, made)["open"]
    # The guide has no approved Hindi, and nothing falls back to English.
    assert {(x["code"], x["at"]) for x in draft["problems"]} == {
        ("rule_uncited", "r2"), ("cited_language", "r1"),
    }  # fmt: skip
    sent = {"row_version": draft["row_version"]}
    assert code(school.author("POST", f"{path}/submit", json=sent)) == (422, "has_problems")


def test_a_withdrawn_guide_changes_readiness_and_pauses_practice(
    school: School, guide: dict[str, Any], scenario: str
) -> None:
    course = school.live(lesson(guide_ids=[guide["guide_id"]]))
    path = {"code": "P1", "title": "Path", "course_ids": [course["id"]]}
    ok(school.lead("POST", "/api/paths", json=path), 201)

    def ready() -> tuple[str, str, bool, bool]:
        seen = ok(school.lead("GET", "/api/readiness"))
        c = next(x for x in seen["courses"] if x["id"] == course["id"])
        return seen["paths"][0]["status"], c["status"], c["guides"][0]["live"], (
            c["scenarios"][0]["paused"]
        )  # fmt: skip

    assert ready() == ("ready", "ready", True, False)
    who = school.learner()
    finished = choose(who, begin(who, scenario), "a", "a")
    going = begin(who, scenario)
    ok(school.post(school.sme, school.version(guide["id"]), "withdraw", reason="Unsafe"))
    assert ready() == ("gap", "gap", False, True)
    assert code(who("POST", f"/api/practice/{scenario}/attempts", json={"mode": "assisted"})) == (
        409, "paused",
    )  # fmt: skip
    sent = {"choice": "a", "after": 0}
    assert code(who("POST", f"/api/practice/attempts/{going['id']}/choice", json=sent)) == (
        409, "paused",
    )  # fmt: skip
    # The result stays, but the withdrawn words are not repeated.
    old = who("GET", f"/api/practice/attempts/{finished['id']}")
    assert ok(old)["result"]["score"] == 100
    assert "Never bypass" not in old.text
    assert ok(old)["result"]["rules"][0]["guidance"]["reason"] == "withdrawn"
    assert ok(who("GET", "/api/practice"))[0]["paused"]


def test_new_wording_pauses_practice_until_it_is_approved_again(
    school: School, guide: dict[str, Any], scenario: str
) -> None:
    def reword(doc: dict[str, Any]) -> None:
        line = next(b for b in doc["blocks"] if b["type"] == "prohibition")
        line.update(text="Never bypass or tape the interlock.", uncited_reason="Safety notice 4")

    who = school.learner()
    begun = begin(who, scenario)
    school.publish(school.next_version(guide, reword))
    seen = shown(school, scenario)
    assert seen["paused"]
    assert [c["changed"] for c in seen["live"]["citations"]] == [True, False]
    ok(school.author("POST", f"/api/scenarios/{scenario}/versions"), 201)
    published(school, scenario)
    assert not shown(school, scenario)["paused"]
    # An attempt on the old version has ended; a new one starts from the beginning.
    again = begin(who, scenario)
    assert again["id"] != begun["id"]
    done = choose(who, again, "a", "a")
    assert done["result"]["rules"][0]["guidance"]["text"] == "Never bypass or tape the interlock."


def test_practice_on_restricted_guidance_is_not_named(school: School) -> None:
    draft = school.draft()
    guide = school.publish(school.edited(draft, lambda d: d.update(audience=["engineer"])))
    made = written(school, guide)
    published(school, made)
    outsider, insider = school.learner(work_role="operator"), school.learner(work_role="engineer")
    assert ok(outsider("GET", "/api/practice")) == []
    start = f"/api/practice/{made}/attempts"
    assert outsider("POST", start, json={"mode": "assisted"}).status_code == 404
    assert len(ok(insider("GET", "/api/practice"))) == 1


def test_authors_try_a_draft_without_keeping_anything(
    school: School, guide: dict[str, Any]
) -> None:
    made = written(school, guide)
    path = f"/api/scenario-versions/{shown(school, made)['open']['id']}/try"
    got = ok(school.author("POST", path, json={"mode": "assisted", "choices": ["a", "b"]}))
    assert (got["id"], got["result"]["score"], got["result"]["passed"]) == (None, 50, False)
    wrong = {"mode": "assisted", "choices": ["z"]}
    assert code(school.author("POST", path, json=wrong)) == (422, "unknown_choice")
    kept = sql("SELECT count(*) FROM core.scenario_attempts WHERE tenant_id = %s", school.org)
    assert kept == [(0,)]


def test_scenarios_of_another_client_are_out_of_reach(
    school: School, scenario: str, client: Any
) -> None:
    other = School(client)
    live = shown(school, scenario)["live"]
    assert other.author("GET", f"/api/scenarios/{scenario}").status_code == 404
    path = f"/api/scenario-versions/{live['id']}"
    for action, sent in (
        ("withdraw", {"row_version": 1}), ("try", {"mode": "assisted", "choices": []}),
    ):  # fmt: skip
        assert other.author("POST", f"{path}/{action}", json=sent).status_code == 404
    who = other.learner()
    start = f"/api/practice/{scenario}/attempts"
    assert who("POST", start, json={"mode": "assisted"}).status_code == 404
    assert ok(who("GET", "/api/practice")) == []
    assert ok(other.author("GET", "/api/scenarios")) == []
