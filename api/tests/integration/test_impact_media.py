"""P2.6 and P2.8: what a change touches, how fast it stops, and media that must match its text."""

from __future__ import annotations

import io
import os
import uuid
from datetime import timedelta
from typing import Any

import httpx
import psycopg
import pytest
from PIL import Image
from pptx import Presentation
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.core.db import session_scope
from app.core.security import utcnow
from tests.conftest import DB, SUPER
from tests.team import HINDI, Team, audit_of, code, ok, run_jobs


def rights(team: Team, **more: Any) -> str:
    body = {"title": "Voice", "holder": "Studio", "licence": "Unlimited training use", **more}
    return str(ok(team.media("POST", "/api/rights", json=body), 201)["id"])


def mp3() -> bytes:
    return b"ID3\x04\0\0\0\0\0\0" + os.urandom(400)


def png() -> bytes:
    out = io.BytesIO()
    Image.effect_noise((40, 30), 60).save(out, "PNG")
    return out.getvalue()


def make(team: Team, v: dict[str, Any], kind: str, language: str = "en", **more: Any) -> Any:
    body = {
        "version_id": v["id"],
        "language": language,
        "kind": kind,
        "title": kind,
        "rights_id": more.pop("rights_id", None) or rights(team),
        **more,
    }
    if kind == "audio":
        body.setdefault("upload_id", team.upload(team.media, "audio", "a.mp3", mp3()))
    r = team.media("POST", "/api/media", json=body)
    run_jobs(team.org)
    return r


def current(team: Team, v: dict[str, Any], media_id: str) -> dict[str, Any]:
    rows = ok(team.media("GET", f"/api/guides/{v['guide_id']}/media"))
    return next(m for m in rows if m["id"] == media_id)


def step(team: Team, who: Any, m: dict[str, Any], action: str) -> httpx.Response:
    return who("POST", f"/api/media/{m['id']}/{action}", json={"row_version": m["row_version"]})


def approved(team: Team, v: dict[str, Any], kind: str, language: str = "en", **more: Any) -> Any:
    m = current(team, v, ok(make(team, v, kind, language, **more), 201)["id"])
    if kind == "audio":
        who = team.bilingual if language == "hi" else team.staff(("bilingual_reviewer",), ("en",))
        m = ok(step(team, who, m, "listened"))
    m = ok(step(team, team.sme, m, "approve"))
    assert m["state"] == "approved"
    return m


def refs(team: Team, v: dict[str, Any], language: str = "en") -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = team.read(v["guide_key"], language=language)["media_refs"]
    return out


def depend(team: Team, v: dict[str, Any], kind: str, name: str, *, fixed: bool = True) -> None:
    with session_scope(team.org) as db:
        db.execute(
            text(
                "INSERT INTO core.guide_dependents (id, tenant_id, guide_id, version_id, kind, ref,"
                " name, state, created_at) VALUES (gen_random_uuid(), :t, :g, :v, :k, :r, :n,"
                " 'active', now())"
            ),
            {"t": team.org, "g": v["guide_id"], "v": v["id"] if fixed else None, "k": kind,
             "r": str(uuid.uuid4()), "n": name},
        )  # fmt: skip


# ---------------------------------------------------------------------------- impact


def test_a_change_is_shown_in_every_language(team: Team) -> None:
    v = team.publish()
    team.approve_translation(team.translate(v))

    def change(b: dict[str, Any]) -> None:
        b["blocks"][1]["text"] = "Wait 10 minutes."
        b["blocks"][3], b["blocks"][4] = b["blocks"][4], b["blocks"][3]
        b["blocks"].pop(0)

    new = team.next_version(v, change)
    words = HINDI | {"Wait 10 minutes.": "10 मिनट रुकें।"}
    team.translate(new, words=words)
    out = ok(team.sme("GET", f"/api/versions/{new['id']}/impact"))
    assert out["compared_with"]["number"] == 1
    assert [d["language"] for d in out["languages"]] == ["en", "hi"]
    for diff, before, after in (
        (out["languages"][0], "5", "10"),
        (out["languages"][1], "5", "10"),
    ):
        rows = {r["status"] for r in diff["rows"]}
        assert rows == {"removed", "changed", "same"}
        assert diff["rows"][0]["status"] == "removed"
        (changed,) = [r for r in diff["rows"] if r["status"] == "changed"]
        ops = {(p["op"], p["text"]) for p in changed["pieces"]}
        assert {("removed", before), ("added", after)} <= ops
        assert sum(r["moved"] for r in diff["rows"]) == 1
    assert out["languages_lost"] == ["hi"]  # readers lose it if this is published today


def test_everything_that_uses_a_guide_is_listed_before_confirming(team: Team) -> None:
    v = team.publish()
    audio = approved(team, v, "audio")
    depend(team, v, "course", "Pump course", fixed=False)
    depend(team, v, "package", "Rider app 3")
    depend(team, v, "host", "Rider app", fixed=False)
    out = ok(team.sme("GET", f"/api/versions/{v['id']}/impact"))
    assert [m["id"] for m in out["media"]] == [audio["id"]]
    seen = {d["kind"]: (d["count"], d["names"], d["hidden"]) for d in out["dependents"]}
    # An expert may see packages. Courses and hosts are only counted for them.
    assert seen == {
        "package": (1, ["Rider app 3"], False),
        "course": (1, [], True),
        "host": (1, [], True),
    }
    assert "Pump course" not in str(out)
    theirs = ok(team.author("GET", f"/api/versions/{v['id']}/impact"))["dependents"]
    assert {d["kind"]: d["names"] for d in theirs}["course"] == ["Pump course"]


def test_withdrawal_stops_everything_at_its_commit(team: Team) -> None:
    v = team.publish()
    team.approve_translation(team.translate(v))
    audio = approved(team, v, "audio")
    slides = approved(team, v, "slides", "hi")
    depend(team, v, "package", "Rider app 3")
    depend(team, v, "course", "Follows the guide", fixed=False)
    assert team.read(v["guide_key"])["outcome"] == "answer"

    v = ok(team.post(team.sme, v, "withdraw", reason="The valve is wrong"))
    for language in ("en", "hi"):
        answer = team.read(v["guide_key"], language=language)
        assert (answer["outcome"], answer["reason"]) == ("abstain", "WITHDRAWN")
        assert answer["content"] is None and answer["media_refs"] is None
    assert ok(team.worker("GET", "/api/knowledge/guides?language=en")) == []
    for m in (audio, slides):
        now = current(team, v, m["id"])
        assert (now["state"], now["reason"]) == ("stale", "guide_withdrawn")
    with session_scope(team.org) as db:
        states = dict(db.execute(text("SELECT name, state FROM core.guide_dependents")).all())
    assert states == {"Rider app 3": "withdrawn_content", "Follows the guide": "active"}
    (entry,) = audit_of(team.org, "guide.withdrawn")
    assert (entry["translations"], entry["media"], entry["packages"]) == (1, 2, 1)
    assert "valve" not in str(entry)


def test_an_open_request_sees_the_old_or_the_new_answer_and_nothing_between(team: Team) -> None:
    """Until the commit people read the guide. The next request after it is refused."""
    v = team.publish()
    with psycopg.connect(f"{SUPER}/{DB}") as c:
        c.execute(
            "UPDATE core.guide_versions SET state = 'withdrawn', stop_reason = 'x' WHERE id = %s",
            (v["id"],),
        )
        assert team.read(v["guide_key"])["outcome"] == "answer"
        c.commit()
    assert team.read(v["guide_key"])["reason"] == "WITHDRAWN"


def test_only_someone_who_could_read_it_learns_of_a_withdrawal(team: Team) -> None:
    v = team.edited(team.draft(), lambda b: b.update(audience=["Supervisor"]))
    v = team.publish(v)
    supervisor, operator = team.reader("supervisor"), team.reader("operator")
    nobody = team.reader(None)
    key = v["guide_key"]
    assert team.read(key, supervisor)["outcome"] == "answer"
    for reader in (operator, nobody):
        answer = team.read(key, reader)
        assert (answer["outcome"], answer["reason"]) == ("not_permitted", "RESTRICTED_ROLE")
        assert ok(reader("GET", "/api/knowledge/guides?language=en")) == []
    ok(team.post(team.sme, v, "withdraw", reason="Old"))
    assert team.read(key, supervisor)["reason"] == "WITHDRAWN"
    unknown = team.read("no.such-guide", operator)
    gone = team.read(key, operator)
    assert {**gone, "request_id": ""} == {**unknown, "request_id": ""}


def test_a_pause_can_end(team: Team) -> None:
    v = team.publish()
    ok(team.post(team.sme, v, "suspend", reason="Checking a report"))
    answer = team.read(v["guide_key"])
    assert (answer["reason"], answer["reason_detail"]) == ("WITHDRAWN", "suspended")
    ok(team.post(team.sme, v, "resume"))
    assert team.read(v["guide_key"])["outcome"] == "answer"


def test_an_answer_cites_its_document(team: Team) -> None:
    v = team.publish()
    source = team.read(v["guide_key"])["source_citation"]
    assert (source["document_key"], source["revision"]) == ("SOP-1", 1)
    assert source["section"] == "Pump restart" and 0 < source["span_start"] < source["span_end"]


# ---------------------------------------------------------------------------- media


def test_audio_needs_a_listener_and_then_an_approver(team: Team) -> None:
    v = team.publish()
    m = ok(make(team, v, "audio"), 201)
    assert (m["state"], m["mine"]) == ("draft", True) and refs(team, v) == []
    assert code(step(team, team.sme, m, "approve")) == (409, "not_listened")
    assert code(step(team, team.bilingual, m, "listened")) == (403, "not_qualified")  # hi, ar only
    english = team.staff(("bilingual_reviewer",), ("en",))
    m = ok(step(team, english, m, "listened"))
    m = ok(step(team, team.sme, m, "approve"))
    (ref,) = refs(team, v)
    assert ref["media_id"] == m["id"] and ref["approval_state"] == "approved"
    assert ref["object_version_hash"] == v["content_hash"]
    played = httpx.get(ref["rendition_uri"])
    assert played.content.startswith(b"ID3") and played.headers["content-type"] == "audio/mpeg"


def test_a_producer_cannot_pass_their_own_work(team: Team) -> None:
    v = team.publish()
    m = ok(make(team, v, "diagram", upload_id=team.upload(team.media, "image", "d.png", png()),
                labels=[{"x": 0.5, "y": 0.5, "text": "V-12"}]), 201)  # fmt: skip
    assert code(step(team, team.media, m, "approve")) == (403, "missing_capability")
    alone = team.staff(("media_producer", "sme"))
    team.people["media"] = alone
    m = ok(make(team, v, "slides"), 201)
    m = current(team, v, m["id"])
    assert code(step(team, alone, m, "approve")) == (403, "own_work")
    with pytest.raises(DBAPIError, match="not_self_approved"), session_scope(team.org) as db:
        db.execute(
            text(
                "UPDATE core.media_assets SET state = 'approved', approved_by_ref = created_by_ref"
                " WHERE id = :m"
            ),
            {"m": m["id"]},
        )


def test_slides_from_a_client_template_hold_every_hazard(team: Team) -> None:
    v = team.publish()
    deck = Presentation()
    deck.slide_width = 10_000_000
    out = io.BytesIO()
    deck.save(out)
    upload = team.upload(team.media, "template", "client.pptx", out.getvalue())
    template = ok(
        team.media("POST", "/api/slide-templates", json={"upload_id": upload, "name": "Client"}),
        201,
    )
    m = ok(make(team, v, "slides", template_id=template["id"]), 201)
    assert m["state"] == "building"
    m = ok(step(team, team.sme, current(team, v, m["id"]), "approve"))
    made = Presentation(io.BytesIO(httpx.get(refs(team, v)[0]["rendition_uri"]).content))
    assert made.slide_width == 10_000_000
    words = "\n".join(s.text_frame.text for x in made.slides for s in x.shapes if s.has_text_frame)
    for b in v["blocks"]:
        assert b["text"] in words


def test_a_script_holds_only_approved_words(team: Team) -> None:
    v = team.draft()
    path = f"/api/versions/{v['id']}/script?language="
    assert code(team.media("GET", path + "en")) == (409, "not_published")
    v = team.publish(v)
    script = ok(team.media("GET", path + "en"))
    assert [x["text"] for x in script["lines"]] == [b["text"] for b in v["blocks"]]
    assert script["lines"][2]["label"] == "Warning"
    assert code(team.media("GET", path + "hi")) == (409, "language_not_approved")
    assert code(make(team, v, "slides", "hi")) == (409, "language_not_approved")


def test_a_diagram_label_cannot_state_other_values(team: Team) -> None:
    v = team.publish()
    upload = team.upload(team.media, "image", "d.png", png())
    key = v["blocks"][0]["key"]
    for label in ({"text": "V-21"}, {"text": "5 minutes", "block_key": key}):
        r = make(team, v, "diagram", upload_id=upload, labels=[{"x": 0.1, "y": 0.2, **label}])
        assert code(r) == (422, "values_changed")
    m = approved(team, v, "diagram", upload_id=upload,
                 labels=[{"x": 0.1, "y": 0.2, "text": "Valve V-12", "block_key": key}])  # fmt: skip
    assert m["labels"][0]["text"] == "Valve V-12"


def test_expired_rights_stop_approval_and_delivery(team: Team) -> None:
    v = team.publish()
    past, soon = utcnow() - timedelta(days=1), utcnow() + timedelta(days=30)
    old = rights(team, expires_at=past.isoformat())
    assert code(make(team, v, "slides", rights_id=old)) == (409, "rights_expired")
    assert code(make(team, v, "slides", rights_id=str(uuid.uuid4()))) == (422, "rights_required")

    good = rights(team, expires_at=soon.isoformat())
    first = approved(team, v, "slides", rights_id=good)
    waiting = current(team, v, ok(make(team, v, "slides", rights_id=good), 201)["id"])
    assert [r["media_id"] for r in refs(team, v)] == [first["id"]]
    body = {"row_version": 1, "licence": "Ended", "expires_at": past.isoformat()}
    ok(team.media("PUT", f"/api/rights/{good}", json=body))
    assert refs(team, v) == []
    assert code(step(team, team.sme, waiting, "approve")) == (409, "rights_expired")


def test_a_changed_text_takes_media_out_of_use(team: Team) -> None:
    v = team.publish()
    m = approved(team, v, "slides")
    new = team.publish(
        team.next_version(v, lambda b: b["blocks"][1].update(text="Wait 10 minutes."))
    )
    now = current(team, v, m["id"])
    assert (now["state"], now["reason"]) == ("stale", "text_changed")
    assert refs(team, new) == []
    assert code(step(team, team.media, now, "keep")) == (409, "not_pending")


def test_a_minor_revision_keeps_audio_playing(team: Team) -> None:
    v = team.publish()
    m = approved(team, v, "audio")
    change = lambda b: b["blocks"][0].update(text="Close the valve V-12.")  # noqa: E731
    new = team.publish(team.next_version(v, change), minor=True)
    (ref,) = refs(team, new)
    assert ref["approval_state"] == "minor_revision_pending"
    assert ref["object_version_hash"] == v["content_hash"] != new["content_hash"]
    now = current(team, v, m["id"])
    kept = ok(step(team, team.media, now, "keep"))
    assert kept["state"] == "approved" and kept["plays_with_id"] == new["id"]


def test_media_in_another_language_follows_its_own_text(team: Team) -> None:
    v = team.publish()
    team.approve_translation(team.translate(v))
    m = approved(team, v, "audio", "hi")
    change = lambda b: b["blocks"][0].update(text="Close the valve V-12.")  # noqa: E731
    new = team.publish(team.next_version(v, change), minor=True)
    # No approved Hindi yet, so nothing in Hindi is served, but the recording is not lost.
    assert team.read(v["guide_key"], language="hi")["outcome"] == "abstain"
    assert current(team, v, m["id"])["state"] == "approved"
    words = HINDI | {"Close the valve V-12.": HINDI["Close valve V-12."]}
    team.approve_translation(team.translate(new, words=words))
    (ref,) = refs(team, new, "hi")
    assert ref["approval_state"] == "approved"  # the Hindi words are the same
    # A correction that changes a hazard sentence ends it.
    words |= {"Never bypass the interlock.": "इंटरलॉक को बायपास करना मना है।"}
    team.approve_translation(team.translate(new, words=words))
    assert refs(team, new, "hi") == []
    assert current(team, v, m["id"])["state"] == "stale"


def test_media_does_not_cross_organisations(team: Team, client) -> None:  # type: ignore[no-untyped-def]
    v = team.publish()
    m = ok(make(team, v, "slides"), 201)
    other = Team(client)
    r = other.media("POST", f"/api/media/{m['id']}/withdraw")
    assert r.status_code == 404
    theirs = rights(other)
    assert code(make(team, v, "slides", rights_id=theirs)) == (422, "rights_required")
    assert ok(other.media("GET", "/api/slide-templates")) == []
