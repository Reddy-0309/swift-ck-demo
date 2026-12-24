"""P2.1 and P2.5: who may approve what, in which order, and that SQL refuses the rest."""

from __future__ import annotations

import uuid
from datetime import timedelta

import psycopg
import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.core.db import session_scope
from app.core.security import utcnow
from app.jobs import tasks
from tests.conftest import DB, SUPER
from tests.team import SIMPLE, Team, audit_of, body_of, code, ok


def decide(team: Team, who: str, v: dict, **more: object):  # type: ignore[no-untyped-def,type-arg]
    body = {"content_hash": v["content_hash"], "approve": True, **more}
    return team.post(getattr(team, who), v, "decision", **body)


def medium(team: Team) -> dict:  # type: ignore[type-arg]
    v = team.draft()
    r = team.post(
        team.sme, v, "risk", row_version=v["row_version"], risk="MEDIUM", reason="Routine work"
    )
    return ok(r)


# ---------------------------------------------------------------------------- each tier


def test_high_needs_an_expert_then_a_hazard_reviewer(team: Team) -> None:
    v = team.submit(team.draft())
    assert (v["risk"], v["next_role"]) == ("HIGH", "sme")
    # The hazard reviewer cannot go first.
    assert decide(team, "hazard", v).status_code == 403
    v = ok(decide(team, "sme", v))
    assert v["next_role"] == "hazard"
    r = team.post(team.sme, v, "publish", content_hash=v["content_hash"])
    assert code(r) == (409, "approvals_missing")
    v = ok(decide(team, "hazard", v))
    assert v["next_role"] is None and v["state"] == "in_review"
    v = ok(team.post(team.sme, v, "publish", content_hash=v["content_hash"]))
    assert v["state"] == "published" and v["published_by"] == "Demo sme"
    (done,) = audit_of(team.org, "guide.published")
    assert done["content_hash"] == v["content_hash"]


def test_high_is_hazard_checked_every_time(team: Team) -> None:
    v = team.publish()
    v2 = team.next_version(v, lambda b: b["blocks"][0].update(text="Close the valve V-12."))
    v2 = team.approve(team.submit(v2), team.sme)
    assert v2["next_role"] == "hazard"


def test_medium_is_hazard_checked_only_when_hazard_text_changed(team: Team) -> None:
    v = team.submit(medium(team))
    assert v["hazard_check_required"]  # a first version always counts as changed
    v = team.approve(v, team.sme, team.hazard)
    v = ok(team.post(team.sme, v, "publish", content_hash=v["content_hash"]))

    same = team.next_version(v, lambda b: b["blocks"][0].update(text="Close the valve V-12."))
    same = team.approve(team.submit(same), team.sme)
    assert same["next_role"] is None and not same["hazard_check_required"]
    same = ok(team.post(team.sme, same, "publish", content_hash=same["content_hash"]))

    def swap(body: dict) -> None:  # type: ignore[type-arg]
        b = body["blocks"]
        b[2], b[3] = b[3], b[2]

    for change in (lambda b: b["blocks"][2].update(text="Hot surface."), swap,
                   lambda b: b["blocks"].pop(3)):  # fmt: skip
        new = team.approve(team.submit(team.next_version(same, change)), team.sme)
        assert new["next_role"] == "hazard"
        ok(team.post(team.author, new, "recall"))
        # Start again from the published text for the next change.
        with psycopg.connect(f"{SUPER}/{DB}") as c:
            c.execute("SET session_replication_role = replica")
            for table in ("approvals", "guide_blocks", "guide_versions"):
                column = "id" if table == "guide_versions" else "version_id"
                c.execute(f"DELETE FROM core.{table} WHERE {column} = %s", (new["id"],))


def test_low_needs_only_an_expert(team: Team) -> None:
    v = team.draft(SIMPLE)
    assert v["risk"] == "MEDIUM"
    v = ok(
        team.post(
            team.sme, v, "risk", row_version=v["row_version"], risk="LOW", reason="Office task"
        )
    )
    v = team.submit(v)
    assert not v["hazard_check_required"]
    v = ok(decide(team, "sme", v))
    assert v["next_role"] is None
    ok(team.post(team.sme2, v, "publish", content_hash=v["content_hash"]))


# ---------------------------------------------------------------------------- risk


def test_hazard_text_can_never_be_low(team: Team) -> None:
    v = team.draft()
    r = team.post(team.sme, v, "risk", row_version=v["row_version"], risk="LOW", reason="x")
    assert code(r) == (422, "hazard_floor")
    low = team.draft(SIMPLE, "SOP-2")
    low = ok(
        team.post(
            team.sme, low, "risk", row_version=low["row_version"], risk="LOW", reason="Office task"
        )
    )
    # Adding a warning later raises it again, and the change is on record.
    low = team.edited(low, lambda b: b["blocks"][0].update(type="warning"))
    assert low["risk"] == "MEDIUM"
    assert audit_of(team.org, "guide.risk_changed")[-1]["by_rule"] is True
    with (
        pytest.raises(DBAPIError, match="hazard text cannot be LOW"),
        session_scope(team.org) as db,
    ):
        db.execute(
            text(
                "UPDATE core.guide_versions SET state = 'in_review', risk = 'LOW',"
                " content_hash = 'h', hazard_hash = 'h' WHERE id = :v"
            ),
            {"v": low["id"]},
        )


def test_lowering_the_risk_needs_an_independent_expert_and_a_reason(team: Team) -> None:
    v = team.draft()
    body = {"row_version": v["row_version"], "risk": "MEDIUM", "reason": "Routine"}
    assert code(team.post(team.author, v, "risk", **body)) == (403, "missing_capability")
    r = team.post(team.sme, v, "risk", **{**body, "reason": " "})
    assert code(r) == (422, "reason_required")
    # An expert who edited the draft is an author.
    ok(team.sme2("PUT", f"/api/versions/{v['id']}", json=body_of(v)))
    body["row_version"] = team.version(v["id"])["row_version"]
    assert code(team.post(team.sme2, v, "risk", **body)) == (403, "own_work")
    v = ok(team.post(team.sme, v, "risk", **body))
    assert v["risk"] == "MEDIUM" and v["comments"][0]["body"] == "HIGH → MEDIUM: Routine"
    entry = audit_of(team.org, "guide.risk_changed")[-1]
    assert (entry["before"], entry["after"]) == ("HIGH", "MEDIUM")
    assert "Routine" not in str(entry)  # free text stays out of the permanent record
    # Raising it needs no expert.
    r = team.post(team.author, v, "risk", row_version=v["row_version"], risk="HIGH")
    assert ok(r)["risk"] == "HIGH"


# ---------------------------------------------------------------------------- independence


def test_no_one_approves_or_publishes_their_own_work(team: Team) -> None:
    v = team.draft()
    ok(team.sme("PUT", f"/api/versions/{v['id']}", json=body_of(v)))
    v = team.submit(v)
    assert code(decide(team, "sme", v)) == (403, "own_work")
    v = team.approve(v, team.sme2, team.hazard)
    r = team.post(team.sme, v, "publish", content_hash=v["content_hash"])
    assert code(r) == (403, "own_work")


def test_one_person_cannot_hold_two_review_roles(team: Team) -> None:
    both = team.staff(("sme", "hazard_reviewer"), ("en",))
    v = team.approve(team.submit(team.draft()), both)
    r = team.post(both, v, "decision", content_hash=v["content_hash"], approve=True)
    assert code(r) == (403, "second_role")


def test_a_hazard_reviewer_needs_the_language_on_record(team: Team) -> None:
    v = team.approve(team.submit(team.draft()), team.sme)
    assert code(decide(team, "hazard_kn", v)) == (403, "not_qualified")


def test_a_decision_is_about_the_text_on_the_screen(team: Team) -> None:
    v = team.submit(team.draft())
    r = team.post(team.sme, v, "decision", content_hash="0" * 64, approve=True)
    assert code(r) == (409, "stale")


def sql(team: Team, statement: str, **values: object) -> None:
    with session_scope(team.org) as db:
        db.execute(text(statement), values)


APPROVE = (
    "INSERT INTO core.approvals (id, tenant_id, version_id, round, kind, decision, language,"
    " content_hash, hazard_hash, actor_ref, at) SELECT gen_random_uuid(), tenant_id, id, round,"
    " :kind, 'approved', language, content_hash, hazard_hash, :who, now()"
    " FROM core.guide_versions WHERE id = :v"
)
PUBLISH = (
    "UPDATE core.guide_versions SET state = 'published', published_at = now(),"
    " effective_from = now(), published_by_ref = :who WHERE id = :v"
)


def editor(team: Team, v: dict) -> str:  # type: ignore[type-arg]
    with session_scope(team.org) as db:
        return str(
            db.scalar(
                text("SELECT editor_refs[1] FROM core.guide_versions WHERE id = :v"), {"v": v["id"]}
            )
        )


def test_sql_refuses_what_the_service_refuses(team: Team) -> None:
    """The application role itself, without the service in between."""
    v = team.submit(team.draft())
    author, other, third = editor(team, v), str(uuid.uuid4()), str(uuid.uuid4())
    with pytest.raises(DBAPIError, match="approves their own work"):
        sql(team, APPROVE, kind="sme", who=author, v=v["id"])
    with pytest.raises(DBAPIError, match="every approval it needs"):
        sql(team, PUBLISH, who=other, v=v["id"])
    sql(team, APPROVE, kind="sme", who=other, v=v["id"])
    with pytest.raises(DBAPIError, match="two roles"):
        sql(team, APPROVE, kind="hazard", who=other, v=v["id"])
    with pytest.raises(DBAPIError, match="every approval it needs"):
        sql(team, PUBLISH, who=other, v=v["id"])
    sql(team, APPROVE, kind="hazard", who=third, v=v["id"])
    with pytest.raises(DBAPIError, match="did not edit"):
        sql(team, PUBLISH, who=author, v=v["id"])
    for statement in ("DELETE FROM core.approvals", "UPDATE core.approvals SET note = 'x'"):
        with pytest.raises(DBAPIError, match="permission denied"):
            sql(team, statement)
    # Back in draft, the authors stay on record.
    sql(team, "UPDATE core.guide_versions SET state = 'draft' WHERE id = :v", v=v["id"])
    with pytest.raises(DBAPIError, match="author cannot be taken off"):
        sql(team, "UPDATE core.guide_versions SET editor_refs = '{x}' WHERE id = :v", v=v["id"])


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE core.guide_versions SET title = 'x' WHERE id = :v",
        "UPDATE core.guide_versions SET risk = 'LOW' WHERE id = :v",
        "UPDATE core.guide_versions SET audience = '{x}' WHERE id = :v",
        "UPDATE core.guide_versions SET content_hash = 'x' WHERE id = :v",
        "UPDATE core.guide_versions SET state = 'draft' WHERE id = :v",
        "UPDATE core.guide_versions SET published_by_ref = 'x' WHERE id = :v",
        "UPDATE core.guide_versions SET effective_from = now() - interval '1 year' WHERE id = :v",
        "UPDATE core.guide_blocks SET text = 'x' WHERE version_id = :v",
        "UPDATE core.guide_blocks SET type = 'note' WHERE version_id = :v",
        "DELETE FROM core.guide_blocks WHERE version_id = :v",
        "DELETE FROM core.guide_versions WHERE id = :v",
        "INSERT INTO core.guide_blocks (tenant_id, version_id, key, position, type, text, origin)"
        " SELECT tenant_id, id, gen_random_uuid(), 99, 'step', 'x', 'written'"
        " FROM core.guide_versions WHERE id = :v",
    ],
)
@pytest.mark.parametrize("who", ["the application", "the table owner"])
def test_a_published_version_cannot_be_changed_in_sql(team: Team, statement: str, who: str) -> None:
    v = team.publish()
    with pytest.raises((DBAPIError, psycopg.Error), match=r"cannot|only an unsubmitted"):
        if who == "the application":
            sql(team, statement, v=v["id"])
        else:
            from tests.conftest import url

            with psycopg.connect(url("swift_owner")) as c:
                c.execute("SELECT set_config('app.current_tenant', %s, true)", (team.org,))
                c.execute(statement.replace(":v", "%s"), (v["id"],))
    assert team.version(v["id"])["blocks"] == v["blocks"]


# ---------------------------------------------------------------------------- every state


def in_state(team: Team, state: str) -> dict:  # type: ignore[type-arg]
    if state == "draft":
        return team.draft()
    if state == "in_review":
        return team.submit(team.draft())
    v = team.publish()
    if state == "suspended":
        v = ok(team.post(team.sme, v, "suspend", reason="Checking"))
    elif state == "withdrawn":
        v = ok(team.post(team.sme, v, "withdraw", reason="Wrong valve"))
    elif state == "superseded":
        change = lambda b: b["blocks"][0].update(text="Close the valve V-12.")  # noqa: E731
        team.publish(team.next_version(v, change))
        v = team.version(v["id"])
    assert v["state"] == state
    return v


ALLOWED = {
    "draft": {"submit"},
    "in_review": {"recall", "decision"},
    "published": {"suspend", "withdraw"},
    "suspended": {"resume", "withdraw"},
    "superseded": {"withdraw"},
    "withdrawn": set(),
}


@pytest.mark.parametrize("state", ALLOWED)
def test_only_some_steps_fit_each_state(team: Team, state: str) -> None:
    v = in_state(team, state)
    note = {"reason": "Because"}
    text_ = {"content_hash": v["content_hash"] or "0" * 64}
    steps = {
        "submit": (team.author, {"row_version": v["row_version"]}),
        "recall": (team.author, {}),
        "decision": (team.sme, {**text_, "approve": True}),
        "publish": (team.sme, text_),
        "suspend": (team.sme, note),
        "resume": (team.sme, {}),
        "withdraw": (team.sme, note),
    }
    for name, (who, body) in steps.items():
        if name not in ALLOWED[state]:
            r = team.post(who, v, name, **body)
            assert r.status_code == 409, f"{name} on {state}: {r.text}"
    r = team.author("PUT", f"/api/versions/{v['id']}", json=body_of(v))
    assert r.status_code == (200 if state == "draft" else 409)
    assert team.version(v["id"])["state"] == state


@pytest.mark.parametrize("step", ["suspend", "withdraw"])
def test_stopping_a_guide_needs_a_reason(team: Team, step: str) -> None:
    v = team.publish()
    assert code(team.post(team.sme, v, step, reason="  ")) == (422, "reason_required")
    assert team.version(v["id"])["state"] == "published"


def test_a_returned_version_starts_a_new_round(team: Team) -> None:
    v = team.submit(team.draft())
    r = team.post(team.sme, v, "decision", content_hash=v["content_hash"], approve=False)
    assert code(r) == (422, "reason_required")
    v = ok(decide(team, "sme", v))
    r = team.post(
        team.hazard, v, "decision", content_hash=v["content_hash"], approve=False, note="Add PPE"
    )
    v = ok(r)
    assert v["state"] == "draft" and v["decisions"][-1]["note"] == "Add PPE"
    v = team.submit(v)
    # The expert's earlier approval belongs to the first round.
    assert (v["round"], v["next_role"]) == (2, "sme")


def test_a_fully_approved_version_can_still_be_returned(team: Team) -> None:
    v = team.approve(team.submit(team.draft()), team.sme, team.hazard)
    r = team.post(
        team.sme2, v, "decision", content_hash=v["content_hash"], approve=False, note="Wait"
    )
    assert ok(r)["state"] == "draft"


def test_only_one_draft_at_a_time(team: Team) -> None:
    v = team.publish()
    team.next_version(v)
    r = team.author("POST", f"/api/guides/{v['guide_id']}/versions")
    assert code(r) == (409, "draft_exists")


# ---------------------------------------------------------------------------- minor revisions


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        (lambda b: b["blocks"][1].update(text="Wait 6 minutes."), "numbers_or_codes"),
        (lambda b: b["blocks"][0].update(text="Close valve V-13."), "numbers_or_codes"),
        (lambda b: b["blocks"][2].update(text="Very hot surface above 60 °C."), "hazard_text"),
        (lambda b: b["blocks"].reverse(), "structure"),
        (lambda b: b["blocks"].pop(), "structure"),
        (lambda b: b.update(audience=["supervisor"]), "details"),
    ],
)
def test_these_are_never_minor(team: Team, change, reason: str) -> None:  # type: ignore[no-untyped-def]
    v = team.next_version(team.publish(), change)
    assert reason in v["not_minor"]
    r = team.post(team.author, v, "submit", row_version=v["row_version"], minor=True)
    assert code(r) == (422, "not_minor")


def test_the_expert_confirms_that_a_change_is_minor(team: Team) -> None:
    v = team.next_version(
        team.publish(), lambda b: b["blocks"][0].update(text="Close the valve V-12.")
    )
    assert v["not_minor"] == []
    v = team.submit(v, minor=True)
    assert code(decide(team, "sme", v)) == (422, "minor_not_confirmed")
    ok(decide(team, "sme", v, confirm_minor=True))
    assert audit_of(team.org, "guide.approved")[-1]["minor"] is True


def test_a_first_version_is_not_minor(team: Team) -> None:
    v = team.draft()
    r = team.post(team.author, v, "submit", row_version=v["row_version"], minor=True)
    assert code(r) == (422, "not_minor")


# ---------------------------------------------------------------------------- dates


def test_a_version_can_wait_for_its_date(team: Team) -> None:
    v = team.publish()
    new = team.next_version(v, lambda b: b["blocks"][1].update(text="Wait 10 minutes."))
    later = (utcnow() + timedelta(days=2)).isoformat()
    new = team.publish(new, effective_from=later)
    answer = team.read(v["guide_key"])
    assert answer["object_version"] == 1 and answer["effective_to"] == new["effective_from"]
    assert team.version(v["id"])["state"] == "published"

    # The day comes. Answers follow the date at once; the hourly job tidies up behind it.
    with psycopg.connect(f"{SUPER}/{DB}") as c:
        c.execute("SET session_replication_role = replica")
        c.execute(
            "UPDATE core.guide_versions SET effective_from = effective_from - interval '3 days',"
            " effective_to = effective_to - interval '3 days' WHERE guide_id = %s",
            (v["guide_id"],),
        )
    assert team.read(v["guide_key"])["object_version"] == 2
    tasks.sweep(0)
    assert team.version(v["id"])["state"] == "superseded"
    tasks.sweep(0)
    assert len(audit_of(team.org, "guide.superseded")) == 1


# ---------------------------------------------------------------------------- my work


def test_reviews_list_only_what_this_person_may_judge(team: Team) -> None:
    def kinds(name: str) -> list[str]:
        return [t["kind"] for t in ok(getattr(team, name)("GET", "/api/reviews"))]

    v = team.submit(team.draft())
    assert kinds("sme") == ["sme"] and kinds("hazard") == [] == kinds("author")
    v = team.approve(v, team.sme)
    assert kinds("sme") == [] and kinds("hazard") == ["hazard"] and kinds("hazard_kn") == []
    v = team.approve(v, team.hazard)
    assert kinds("sme") == ["publish"]
    team.post(team.sme, v, "publish", content_hash=v["content_hash"])
    assert kinds("sme") == []


def test_the_reference_names_people_by_pseudonym(team: Team) -> None:
    v = team.publish()
    ref = ok(team.sme("GET", f"/api/versions/{v['id']}/reference"))
    assert ref["approval_state"] == "published" and len(ref["spans"]) == len(v["blocks"])
    uuid.UUID(ref["approver"])
    assert len(ref["source_hash"]) == 64 and "Demo" not in str(ref)


def test_guides_do_not_cross_organisations(team: Team, client) -> None:  # type: ignore[no-untyped-def]
    v = team.publish()
    other = Team(client)
    for path in (f"/api/versions/{v['id']}", f"/api/guides/{v['guide_id']}",
                 f"/api/versions/{v['id']}/impact", f"/api/versions/{v['id']}/reference",
                 f"/api/guides/{v['guide_id']}/media", f"/api/sources/{v['source_id']}",
                 ):  # fmt: skip
        assert other.sme("GET", path).status_code == 404, path
    r = other.post(other.sme, v, "withdraw", reason="Mine now")
    assert r.status_code == 404
    assert other.read(v["guide_key"])["reason"] == "NO_APPROVED_MATCH"
    assert ok(other.worker("GET", "/api/knowledge/guides?language=en")) == []
    # Another organisation may hold the same document without learning of this one.
    assert other.source()
