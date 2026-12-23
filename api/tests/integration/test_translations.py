"""P2.7: translations keep every number and code, and people qualified in the language approve."""

from __future__ import annotations

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.core.db import session_scope
from tests.team import HINDI, SIMPLE, Team, audit_of, code, ok

ARABIC = {
    "Pump restart": "إعادة تشغيل المضخة",
    "Close valve V-12.": "أغلق الصمام V-12.",
    "Wait 5 minutes.": "انتظر ٥ دقائق.",
    "Hot surface above 60 °C.": "سطح ساخن أعلى من 60 °C.",
    "Never bypass the interlock.": "لا تتجاوز نظام التعشيق أبداً.",
    "Contact your supervisor if the pressure does not drop.": "اتصل بالمشرف إذا لم ينخفض الضغط.",
}


@pytest.mark.parametrize(("language", "words"), [("hi", HINDI), ("ar", ARABIC)])
def test_a_translation_is_read_only_after_both_checks(
    team: Team, language: str, words: dict[str, str]
) -> None:
    v = team.publish()
    key = v["guide_key"]

    def refused() -> dict:  # type: ignore[type-arg]
        answer = team.read(key, language=language)
        assert (answer["reason"], answer["available_languages"]) == (
            "LANGUAGE_NOT_APPROVED",
            ["en"],
        )
        return answer

    refused()
    t = team.translate(v, language, words)
    assert (t["state"], t["problems"]) == ("draft", [])
    refused()
    t = ok(team.tr(team.author2, t, "submit", row_version=t["row_version"]))
    t = ok(team.tr(team.bilingual, t, "decision", content_hash=t["content_hash"], approve=True))
    assert t["state"] == "hazard_check"
    refused()
    t = ok(team.tr(team.hazard, t, "decision", content_hash=t["content_hash"], approve=True))
    assert t["state"] == "approved"
    answer = team.read(key, language=language)
    assert answer["outcome"] == "answer" and answer["title"] == words["Pump restart"]
    assert [b["text"] for b in answer["content"]][:2] == [
        words["Close valve V-12."],
        words["Wait 5 minutes."],
    ]
    assert answer["language_version_id"] == t["id"]


@pytest.mark.parametrize(
    "wrong",
    ["6 मिनट रुकें।", "5 घंटे रुकें।", "थोड़ा रुकें।", "5 मिनट, फिर 2 मिनट रुकें।"],
)
def test_a_changed_number_or_unit_stops_it(team: Team, wrong: str) -> None:
    t = team.translate(team.publish(), words=HINDI | {"Wait 5 minutes.": wrong})
    (problem,) = t["problems"]
    assert problem["code"] == "values_changed"
    assert problem["missing"] or problem["added"]
    r = team.tr(team.author2, t, "submit", row_version=t["row_version"])
    assert code(r) == (422, "values_changed")


def test_an_empty_block_stops_it(team: Team) -> None:
    t = team.translate(team.publish(), words=HINDI | {"Wait 5 minutes.": ""})
    assert t["problems"][0]["code"] == "empty"
    r = team.tr(team.author2, t, "submit", row_version=t["row_version"])
    assert code(r) == (422, "translation_incomplete")


def test_a_translator_never_approves_their_own_words(team: Team) -> None:
    v = team.publish()
    t = team.translate(v)
    # The bilingual reviewer corrects one word, and so becomes a translator.
    body = {"row_version": t["row_version"], "title": t["title"], "blocks": {}}
    t = ok(team.bilingual("PUT", f"/api/translations/{t['id']}", json=body))
    t = ok(team.tr(team.author2, t, "submit", row_version=t["row_version"]))
    r = team.tr(team.bilingual, t, "decision", content_hash=t["content_hash"], approve=True)
    assert code(r) == (403, "own_work")
    with pytest.raises(DBAPIError, match="approves their own work"), session_scope(team.org) as db:
        db.execute(
            text(
                "INSERT INTO core.approvals (id, tenant_id, version_id, translation_id, round,"
                " kind, decision, language, content_hash, hazard_hash, actor_ref, at)"
                " SELECT gen_random_uuid(), tenant_id, version_id, id, round, 'bilingual',"
                " 'approved', language, content_hash, hazard_hash, translator_refs[1], now()"
                " FROM core.translations WHERE id = :t"
            ),
            {"t": t["id"]},
        )
    with pytest.raises(DBAPIError, match="every approval"), session_scope(team.org) as db:
        db.execute(
            text("UPDATE core.translations SET state = 'approved' WHERE id = :t"), {"t": t["id"]}
        )


def test_the_role_alone_is_not_enough(team: Team) -> None:
    t = team.translate(team.publish())
    t = ok(team.tr(team.author2, t, "submit", row_version=t["row_version"]))
    body = {"content_hash": t["content_hash"], "approve": True}
    assert code(team.tr(team.bilingual_kn, t, "decision", **body)) == (403, "not_qualified")
    t = ok(team.tr(team.bilingual, t, "decision", **body))
    assert code(team.tr(team.hazard_kn, t, "decision", **body)) == (403, "not_qualified")
    both = team.staff(("bilingual_reviewer", "hazard_reviewer"), ("hi",))
    ok(team.tr(both, t, "decision", **body))


def test_the_hazard_reviewer_is_not_the_bilingual_reviewer(team: Team) -> None:
    both = team.staff(("bilingual_reviewer", "hazard_reviewer"), ("hi",))
    t = team.translate(team.publish())
    t = ok(team.tr(team.author2, t, "submit", row_version=t["row_version"]))
    body = {"content_hash": t["content_hash"], "approve": True}
    t = ok(team.tr(both, t, "decision", **body))
    assert code(team.tr(both, t, "decision", **body)) == (403, "second_role")


def test_low_needs_one_qualified_person(team: Team) -> None:
    v = team.draft(SIMPLE)
    v = ok(
        team.post(team.sme, v, "risk", row_version=v["row_version"], risk="LOW", reason="Office")
    )
    t = team.approve_translation(team.translate(team.publish(v)), team.bilingual)
    assert [d["kind"] for d in t["decisions"]] == ["bilingual"]


def test_a_translation_waits_for_its_source(team: Team) -> None:
    v = team.draft()
    t = team.translate(v)
    r = team.tr(team.author2, t, "submit", row_version=t["row_version"])
    assert code(r) == (409, "source_not_final")
    # Checked while the source is in review: approved with it, not before it.
    v = team.submit(v)
    t = team.approve_translation(ok(team.author2("GET", f"/api/translations/{t['id']}")))
    assert team.read(v["guide_key"], language="hi")["outcome"] == "abstain"
    v = team.approve(v, team.sme, team.hazard)
    ok(team.post(team.sme, v, "publish", content_hash=v["content_hash"]))
    assert team.read(v["guide_key"], language="hi")["outcome"] == "answer"


def test_reopening_the_source_undoes_its_translations(team: Team) -> None:
    v = team.submit(team.draft())
    team.approve_translation(team.translate(v))
    ok(team.post(team.author, v, "recall"))
    (row,) = team.version(v["id"])["translations"]
    assert row["state"] == "withdrawn"


def test_a_new_version_does_not_inherit_approval(team: Team) -> None:
    v = team.publish()
    team.approve_translation(team.translate(v))
    new = team.publish(
        team.next_version(v, lambda b: b["blocks"][1].update(text="Wait 10 minutes."))
    )
    answer = team.read(v["guide_key"], language="hi")
    assert answer["reason"] == "LANGUAGE_NOT_APPROVED"
    # The next translation starts from the old one. Only the changed block is empty.
    t = ok(
        team.bilingual("POST", f"/api/versions/{new['id']}/translations", json={"language": "hi"}),
        201,
    )
    assert t["origin"] == "copied"
    assert [b["text"] == "" for b in t["blocks"]] == [False, True, False, False, False]
    # Whoever wrote the copied words is still one of its translators.
    assert len(t["translators"]) == 2


def test_a_correction_keeps_the_old_text_until_it_is_approved(team: Team) -> None:
    v = team.publish()
    first = team.approve_translation(team.translate(v))
    better = HINDI | {"Close valve V-12.": "V-12 वाल्व को पूरी तरह बंद करें।"}
    second = team.translate(v, words=better)
    assert second["revision"] == 2
    old = team.read(v["guide_key"], language="hi")
    assert old["content"][0]["text"] == HINDI["Close valve V-12."]
    team.approve_translation(second)
    new = team.read(v["guide_key"], language="hi")
    assert new["content"][0]["text"] == better["Close valve V-12."]
    assert ok(team.sme("GET", f"/api/translations/{first['id']}"))["state"] == "withdrawn"


def test_one_language_can_be_withdrawn(team: Team) -> None:
    v = team.publish()
    t = team.approve_translation(team.translate(v))
    assert code(team.tr(team.bilingual, t, "withdraw", reason="")) == (422, "reason_required")
    ok(team.tr(team.bilingual, t, "withdraw", reason="Wrong word for valve"))
    assert team.read(v["guide_key"], language="hi")["reason"] == "LANGUAGE_NOT_APPROVED"
    assert team.read(v["guide_key"])["outcome"] == "answer"
    assert audit_of(team.org, "translation.withdrawn")[0]["cause"] == "person"


def test_approved_words_cannot_be_changed_in_sql(team: Team) -> None:
    t = team.approve_translation(team.translate(team.publish()))
    for statement in (
        "UPDATE core.translation_blocks SET text = 'x' WHERE translation_id = :t",
        "DELETE FROM core.translation_blocks WHERE translation_id = :t",
        "UPDATE core.translations SET title = 'x' WHERE id = :t",
        "UPDATE core.translations SET translator_refs = '{x}' WHERE id = :t",
        "UPDATE core.translations SET state = 'draft' WHERE id = :t",
        "DELETE FROM core.translations WHERE id = :t",
    ):
        with (
            pytest.raises(DBAPIError, match=r"cannot|only an unsubmitted"),
            session_scope(team.org) as db,
        ):
            db.execute(text(statement), {"t": t["id"]})


def test_two_translators_cannot_overwrite_each_other(team: Team) -> None:
    t = team.translate(team.publish())
    body = {"row_version": t["row_version"], "title": "नया", "blocks": {}}
    ok(team.author2("PUT", f"/api/translations/{t['id']}", json=body))
    r = team.bilingual("PUT", f"/api/translations/{t['id']}", json=body)
    assert code(r) == (409, "stale")


def test_the_source_language_is_not_a_translation(team: Team) -> None:
    v = team.publish()
    for language, status in (("en", 422), ("xx", 422)):
        r = team.author2(
            "POST", f"/api/versions/{v['id']}/translations", json={"language": language}
        )
        assert code(r) == (status, "invalid_language")
