"""P3.1 and P3.2: which guide answers a request, and every reason for not answering."""

from __future__ import annotations

import uuid
from datetime import timedelta
from typing import Any

import httpx
import psycopg
import pytest
from sqlalchemy import text

from app.adapters import embedding
from app.core.config import get_settings
from app.core.db import session_scope
from app.core.security import utcnow
from app.schemas.contracts import C2KnowledgeResponse
from app.services.knowledge import search
from tests.conftest import DB, SUPER, Client
from tests.team import MANUAL, Team, code, ok

PLAIN = """# {title}
1. {first}
Warning: Hot surface above 60 °C.
"""


def ask(who: Client, tenant: str, **context: Any) -> dict[str, Any]:
    body = {
        "contract_version": "1.0", "tenant_id": tenant, "request_id": f"r-{uuid.uuid4().hex}",
        "language": "en", "host_app_id": "swift-app", "host_version": "1", **context,
    }  # fmt: skip
    out: dict[str, Any] = ok(who("POST", "/api/knowledge/resolve", json=body))
    C2KnowledgeResponse.model_validate(out)
    assert out["request_id"] == body["request_id"]
    return out


def why(reply: dict[str, Any]) -> tuple[str, str, str]:
    assert reply["outcome"] != "answer", reply["title"]
    assert not any(reply[k] for k in ("title", "content", "object_id", "source_citation"))
    return reply["outcome"], reply["reason"], reply["reason_detail"]


def guide(team: Team, title: str, first: str, key: str = "", **fields: Any) -> dict[str, Any]:
    v = team.draft(PLAIN.format(title=title, first=first), key or f"D-{uuid.uuid4().hex[:6]}")
    publish = {k: fields.pop(k) for k in ("effective_from",) if k in fields}
    v = team.edited(v, lambda b: b.update(fields))
    return team.publish(v, **publish)


def events(org: str) -> list[dict[str, Any]]:
    with psycopg.connect(f"{SUPER}/{DB}") as c:
        rows = c.execute(
            "SELECT to_jsonb(e) FROM core.knowledge_events e WHERE tenant_id = %s ORDER BY at",
            (org,),
        ).fetchall()
    return [r[0] for r in rows]


NOTHING = ("abstain", "NO_APPROVED_MATCH", "no_applicable_object")
NO_WORDS = ("abstain", "NO_APPROVED_MATCH", "no_confident_match")


# ---------------------------------------------------------------------------- context keys


def test_exact_keys_find_one_guide(team: Team) -> None:
    pump = guide(team, "Pump restart", "Close valve V-12.", task_ids=["T-PUMP"])
    guide(team, "Oven cleaning", "Switch the oven off.", task_ids=["T-OVEN"])
    got = ask(team.worker, team.org, task_id="t-pump")
    assert got["title"] == "Pump restart" and got["object_id"] == pump["guide_id"]
    assert [b["type"] for b in got["content"]] == ["step", "warning"]
    assert got["source_citation"] and got["risk_class"] == "HIGH"
    assert why(ask(team.worker, team.org, task_id="T-NONE")) == NOTHING


def test_a_situation_must_be_covered(team: Team) -> None:
    guide(team, "Normal pickup", "Scan the label.", task_ids=["T-P"])
    guide(team, "Torn box", "Stop the pickup.", task_ids=["T-P"], situation_codes=["TORN"])
    assert ask(team.worker, team.org, task_id="T-P")["title"] == "Normal pickup"
    assert ask(team.worker, team.org, task_id="T-P", situation_code="TORN")["title"] == "Torn box"
    got = ask(team.worker, team.org, task_id="T-P", situation_code="LEAK")
    assert why(got) == ("abstain", "NO_APPROVED_MATCH", "situation_not_covered")


def test_a_guide_for_one_machine_needs_that_machine(team: Team) -> None:
    guide(team, "Check of FL-25", "Test the horn.", task_ids=["T-C"], equipment_models=["FL-25"],
          asset_ids=["FL-25-01"])  # fmt: skip
    got = ask(team.worker, team.org, task_id="T-C")
    assert why(got) == ("need_context", "AMBIGUOUS_CONTEXT", "missing_context")
    assert got["required_context"] == ["equipment_model"]
    for named in ({"equipment_model": "FL-25"}, {"asset_id": "fl-25-01"}):
        assert ask(team.worker, team.org, task_id="T-C", **named)["outcome"] == "answer"
    assert why(ask(team.worker, team.org, task_id="T-C", equipment_model="FL-99")) == NOTHING


def test_two_guides_that_fit_are_not_chosen_between(team: Team) -> None:
    guide(team, "Morning check", "Open the gate.", task_ids=["T-D"], zone_ids=["Z1"])
    guide(team, "Evening check", "Close the gate.", task_ids=["T-D"], zone_ids=["Z2"])
    got = ask(team.worker, team.org, task_id="T-D")
    assert why(got) == ("need_context", "AMBIGUOUS_CONTEXT", "several_objects_apply")
    assert got["required_context"] == ["zone_id", "query"]
    assert ask(team.worker, team.org, task_id="T-D", zone_id="Z2")["title"] == "Evening check"


def test_a_request_without_context_says_what_to_send(team: Team) -> None:
    got = ask(team.worker, team.org)
    assert why(got) == ("need_context", "AMBIGUOUS_CONTEXT", "missing_context")
    assert "query" in got["required_context"]


def test_bad_requests(team: Team) -> None:
    body = {
        "contract_version": "1.0", "tenant_id": team.org, "request_id": "r", "language": "xx",
        "host_app_id": "a", "host_version": "1", "query": "pump",
    }  # fmt: skip
    path = "/api/knowledge/resolve"
    assert team.worker("POST", path, json=body).status_code == 422
    assert (
        team.worker("POST", path, json={**body, "language": "en", "role": "x"}).status_code == 422
    )
    assert team.client()("POST", path, json=body).status_code == 401


# ---------------------------------------------------------------------------- what stays hidden


def test_restricted_text(team: Team) -> None:
    guide(team, "Cash review", "Compare the settlement report.", task_ids=["T-R"],
          audience=["hub_supervisor"])  # fmt: skip
    boss = team.reader("Hub_Supervisor")
    # Someone who names the exact task learns that it is not for them, and nothing else.
    got = ask(team.worker, team.org, task_id="T-R")
    assert why(got) == ("not_permitted", "RESTRICTED_ROLE", "role_not_permitted")
    assert ask(boss, team.org, task_id="T-R")["title"] == "Cash review"
    # A question in words gives the same reply as a question about nothing.
    asked = ask(team.worker, team.org, query="compare the settlement report")
    unknown = ask(team.worker, team.org, query="juggling with flamingos")
    assert why(asked) == why(unknown) == NO_WORDS
    assert asked.keys() == unknown.keys()
    assert ask(boss, team.org, query="compare the settlement report")["outcome"] == "answer"


def test_another_tenant(team: Team, client) -> None:  # type: ignore[no-untyped-def]
    other = Team(client)
    guide(other, "Gold loan", "Weigh the jewellery.", task_ids=["T-G"])
    guide(team, "Pump restart", "Close valve V-12.", task_ids=["T-PUMP"])
    assert why(ask(team.worker, team.org, task_id="T-G")) == NOTHING
    assert why(ask(team.worker, team.org, query="weigh the jewellery")) == NO_WORDS
    got = ask(team.worker, other.org, task_id="T-G")
    assert why(got) == ("not_permitted", "RESTRICTED_ROLE", "tenant_mismatch")
    assert not events(other.org)


def test_future_and_expired_versions_do_not_exist_yet_or_any_more(team: Team) -> None:
    later = (utcnow() + timedelta(days=3)).isoformat()
    guide(team, "Festival hours", "Open at 7.", task_ids=["T-F"], effective_from=later)
    old = guide(team, "Summer rules", "Wear the cotton cap.", task_ids=["T-S"])
    with session_scope(team.org) as db:
        db.execute(
            text("UPDATE core.guide_versions SET effective_to = effective_from WHERE id = :i"),
            {"i": old["id"]},
        )
    for task, words in (("T-F", "festival hours"), ("T-S", "cotton cap")):
        assert why(ask(team.worker, team.org, task_id=task)) == NOTHING
        assert why(ask(team.worker, team.org, query=words)) == NO_WORDS


def test_a_withdrawn_guide_says_so_to_those_who_could_read_it(team: Team) -> None:
    v = guide(team, "Bleach mixing", "Mix the bleach.", task_ids=["T-B"], audience=["operator"])
    ok(team.post(team.sme, v, "withdraw", reason="Wrong dose"))
    gone = ("abstain", "WITHDRAWN", "withdrawn")
    assert why(ask(team.worker, team.org, task_id="T-B")) == gone
    assert why(ask(team.worker, team.org, query="mix the bleach")) == gone
    stranger = team.reader("cook")
    assert why(ask(stranger, team.org, task_id="T-B")) == NOTHING
    assert why(ask(stranger, team.org, query="mix the bleach")) == NO_WORDS


def test_a_new_version_answers_with_its_own_words_only(team: Team) -> None:
    v = guide(team, "Valve check", "Turn the red handle.", task_ids=["T-V"])
    edited = team.next_version(v, lambda b: b["blocks"][0].update(text="Turn the green lever."))
    team.publish(edited)
    got = ask(team.worker, team.org, query="green lever")
    assert (got["object_version"], got["content"][0]["text"]) == (2, "Turn the green lever.")
    assert why(ask(team.worker, team.org, query="red handle")) == NO_WORDS


# ---------------------------------------------------------------------------- languages


def test_another_language_is_named_and_never_used(team: Team) -> None:
    v = team.publish(team.draft(MANUAL))
    got = ask(team.worker, team.org, query="pump restart valve", language="hi")
    assert why(got) == ("abstain", "LANGUAGE_NOT_APPROVED", "language_not_approved")
    assert got["available_languages"] == ["en"]
    t = team.approve_translation(team.translate(v))
    for words in ("पंप चालू", "pump chalu", "valve band karen"):
        reply = ask(team.worker, team.org, query=words, language="hi")
        assert reply["title"] == "पंप फिर चालू करना", words
        assert reply["language_version_id"] == t["id"]
    ok(team.tr(team.bilingual, t, "withdraw", reason="Wrong word"))
    reply = ask(team.worker, team.org, query="pump restart valve", language="hi")
    assert reply["reason"] == "LANGUAGE_NOT_APPROVED"
    with session_scope(team.org) as db:
        left = text("SELECT count(*) FROM core.search_texts WHERE translation_id IS NOT NULL")
        assert db.scalar(left) == 0


# ---------------------------------------------------------------------------- words


def test_questions_in_words(team: Team) -> None:
    guide(team, "Conveyor inspection", "Press EST-1 and measure the belt of CV-1000.")
    guide(team, "Boiler inspection", "Read gauge BG-2 and open the drain.")
    who, org = team.worker, team.org
    for words in ("belt of cv 1000", "CV1000", "conveyer inspecton", "how do I check EST-1?"):
        assert ask(who, org, query=words)["title"] == "Conveyor inspection", words
    got = ask(who, org, query="inspection")
    assert why(got) == ("need_context", "AMBIGUOUS_CONTEXT", "ambiguous_match")
    assert "query" in got["required_context"]
    unknown = ("abstain", "NO_APPROVED_MATCH", "unknown_code")
    assert why(ask(who, org, query="measure the belt of CV-2000")) == unknown
    assert why(ask(who, org, query="???")) == NO_WORDS


def test_the_context_narrows_a_question(team: Team) -> None:
    guide(team, "Oven inspection", "Look at the seal.", equipment_models=["OV-1"])
    guide(team, "Boiler inspection", "Look at the seal.", equipment_models=["BL-1"])
    got = ask(team.worker, team.org, query="inspection seal", equipment_model="BL-1")
    assert got["title"] == "Boiler inspection"


def vectors(calls: list[Any], near: str):  # type: ignore[no-untyped-def]
    def post(url: str, json: dict[str, Any], timeout: float) -> httpx.Response:
        calls.append((url, json, timeout))
        reply = [[1.0, 0.0] if near in t.lower() else [0.0, 1.0] for t in json["input"]]
        return httpx.Response(200, json={"embeddings": reply}, request=httpx.Request("POST", url))

    return post


def test_embeddings_choose_only_between_guides_that_match(
    team: Team, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[Any] = []
    monkeypatch.setattr(get_settings(), "embed_url", "http://embed.test")
    monkeypatch.setattr(get_settings(), "embed_model", "tiny")
    monkeypatch.setattr(embedding, "_paused_until", 0.0)
    monkeypatch.setattr(embedding.httpx, "post", vectors(calls, "boiler"))
    guide(team, "Oven inspection", "Look at the seal.")
    guide(team, "Boiler inspection", "Look at the seal.")
    with session_scope(team.org) as db:
        search.index_missing(db)
    monkeypatch.setattr(embedding.httpx, "post", vectors(calls, "inspection"))
    # The question lies nearest to the boiler guide, but only the words decide who takes part.
    assert ask(team.worker, team.org, query="inspection seal")["title"] == "Boiler inspection"
    assert why(ask(team.worker, team.org, query="flamingos")) == NO_WORDS

    def broken(*_: Any, **__: Any) -> httpx.Response:
        calls.append("down")
        raise httpx.ConnectError("down")

    monkeypatch.setattr(embedding.httpx, "post", broken)
    calls.clear()
    for _ in range(3):
        got = ask(team.worker, team.org, query="inspection seal")
        assert got["reason_detail"] == "ambiguous_match"
        assert ask(team.worker, team.org, query="oven seal")["title"] == "Oven inspection"
    assert calls == ["down"]  # asked once, then left alone for a while


def test_reindex_adds_what_is_missing_and_nothing_twice(team: Team) -> None:
    guide(team, "Pump restart", "Close valve V-12.")
    with session_scope(team.org) as db:
        assert search.index_missing(db) == 0
        db.execute(text("UPDATE core.search_texts SET index_version = 0"))
    assert why(ask(team.worker, team.org, query="pump valve")) == NO_WORDS
    with session_scope(team.org) as db:
        assert search.index_missing(db) == 1
    assert ask(team.worker, team.org, query="pump valve")["outcome"] == "answer"


# ---------------------------------------------------------------------------- events


def test_each_request_leaves_one_event_and_never_the_question(team: Team) -> None:
    v = guide(team, "Pump restart", "Close valve V-12.", task_ids=["T-P"])
    who, org = team.worker, team.org
    ask(who, org, task_id="T-P")
    ask(who, org, query="call asha@example.com or +91 98450 12345 about flamingos")
    ask(who, org)
    ok(who("GET", f"/api/knowledge/guides/{v['guide_key']}?language=hi"))
    rows = events(org)
    assert [r["event_name"] for r in rows] == [
        "knowledge.viewed", "knowledge.abstained", "knowledge.need_context", "knowledge.abstained",
    ]  # fmt: skip
    assert rows[0]["object_id"] == v["guide_id"] and rows[0]["object_version"] == 1
    assert len({r["actor"] for r in rows}) == 1 and rows[0]["channel"] == "app"
    assert "flamingos" not in str(rows)
    # Staff see what was not answered, without who asked or how to reach them.
    needs = ok(team.sme("GET", "/api/knowledge/needs"))
    assert [n["question"] for n in needs] == [None, "call … or … about flamingos"]
    assert not any(rows[0]["actor"] in str(n) for n in needs)
    assert code(who("GET", "/api/knowledge/needs"))[0] == 403


def test_events_cannot_be_changed_by_the_app(team: Team) -> None:
    ask(team.worker, team.org)
    for statement in (
        "UPDATE core.knowledge_events SET actor = 'x'",
        "DELETE FROM core.knowledge_events",
    ):
        with pytest.raises(Exception, match="permission denied"), session_scope(team.org) as db:
            db.execute(text(statement))
