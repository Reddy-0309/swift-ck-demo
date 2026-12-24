"""P5.7 over HTTP: the library, usage found by itself, alerts, and expired rights that block."""

from __future__ import annotations

import io
import zipfile
from datetime import datetime, timedelta
from typing import Any

from PIL import Image

from app.core.db import session_scope, worker_engine
from app.core.security import utcnow
from app.services.studio import rights
from tests.integration.test_impact_media import make, mp3
from tests.school import School, lesson, scorm
from tests.studio import Studio, sql
from tests.team import code, ok


def png() -> bytes:
    out = io.BytesIO()
    Image.effect_noise((40, 30), 60).save(out, "PNG")
    return out.getvalue()


def licence(s: Any, days: float | None = None, **more: Any) -> str:
    end = (utcnow() + timedelta(days=days)).isoformat() if days is not None else None
    body = {
        "title": "Dock photos", "holder": "Photo Co", "licence": "Training", "expires_at": end,
        **more,
    }  # fmt: skip
    return str(ok(s.media("POST", "/api/rights", json=body), 201)["id"])


def asset(s: Any, rights_id: str, data: bytes | None = None, **more: Any) -> str:
    body = {"title": "Forklift", "kind": "image", "rights_id": rights_id, **more}
    if data is not None:
        body["upload_id"] = s.upload(s.media, "image", "photo.png", data)
    return str(ok(s.media("POST", "/api/assets", json=body), 201)["id"])


def renew(s: Any, rights_id: str, days: float) -> None:
    row = next(r for r in ok(s.media("GET", "/api/rights")) if r["id"] == rights_id)
    end = (utcnow() + timedelta(days=days)).isoformat()
    body = {"licence": "Renewed", "expires_at": end, "row_version": row["row_version"]}
    ok(s.media("PUT", f"/api/rights/{rights_id}", json=body))


def expire(rights_id: str) -> None:
    sql("UPDATE core.rights_records SET expires_at = now() - interval '1 hour' WHERE id = %s",
        rights_id)  # fmt: skip


def uses(s: Any, rights_id: str) -> dict[str, Any]:
    found: dict[str, Any] = next(
        r for r in ok(s.media("GET", "/api/rights-uses")) if r["rights_id"] == rights_id
    )
    return found


def picture_step(s: Any, data: bytes) -> dict[str, Any]:
    """The author uploads the same picture again. Only the bytes connect it to the library."""
    upload = s.upload(s.author, "image", "other-name.png", data)
    block = {"type": "image", "text": "A forklift", "upload_id": upload}
    return lesson(body={"kind": "lesson", "blocks": [block]})


def test_the_library_keeps_kits_files_and_their_rights(school: School) -> None:
    r, data = licence(school, 30), png()
    kit = asset(
        school, r, kind="brand_kit", title="Client kit",
        colours=[{"name": "Navy", "value": "#10294D", "use": "Headings"}],
    )  # fmt: skip
    one = asset(school, r, data, kit_id=kit, alt_text="A forklift")
    listed = {a["id"]: a for a in ok(school.author("GET", "/api/assets"))}
    assert listed[kit]["colours"][0]["value"] == "#10294D"
    assert (listed[one]["kit_id"], listed[one]["rights_state"]) == (kit, "expiring")
    assert listed[one]["url"]
    twice = {"title": "Again", "kind": "image", "rights_id": r}
    twice["upload_id"] = school.upload(school.media, "image", "b.png", data)
    assert code(school.media("POST", "/api/assets", json=twice)) == (409, "duplicate_asset")
    wrong = {"title": "x", "kind": "font", "rights_id": r, "kit_id": one}
    assert code(school.media("POST", "/api/assets", json=wrong)) == (422, "unknown_kit")
    body = {"title": "Truck", "kind": "image", "rights_id": r, "archived": True, "row_version": 1}
    ok(school.media("PUT", f"/api/assets/{one}", json=body), 204)
    assert code(school.media("PUT", f"/api/assets/{one}", json=body)) == (409, "stale")
    assert school.author("POST", "/api/assets", json=wrong).status_code == 403


def test_an_ending_licence_lists_every_affected_course_and_guide(school: School) -> None:
    r, data = licence(school, 20), png()
    pic = asset(school, r, data)
    assert uses(school, r)["uses"] == []

    in_lesson = school.live(picture_step(school, data), title="With the picture")
    made = school.packaged(with_file(scorm(), "media/photo.png", data))
    packed = title_of(made)
    school.live(lesson(), title="Without it")
    v = school.publish()
    media = ok(make(school, v, "audio", rights_id=r), 201)
    school.live(lesson(guide_ids=[v["guide_id"]]), title="Links the guide")

    found = uses(school, r)
    assert found["state"] == "expiring"
    by_title = {(u["kind"], u["title"]): u for u in found["uses"]}
    assert set(by_title) == {
        ("course", "With the picture"), ("course", packed), ("course", "Links the guide"),
        ("guide", v["title"]),
    }  # fmt: skip
    assert by_title["course", "With the picture"]["id"] == in_lesson["id"]
    assert by_title["course", "With the picture"]["asset_id"] == pic
    assert by_title["course", packed]["live"] is True
    assert by_title["guide", v["title"]]["live"] is False  # the recording is not approved yet
    assert media["rights"]["id"] == r


def title_of(course: dict[str, Any]) -> str:
    return str((course["published"] or course["draft"])["title"])


def with_file(package: bytes, path: str, data: bytes) -> bytes:
    out = io.BytesIO(package)
    with zipfile.ZipFile(out, "a") as z:
        z.writestr(path, data)
    return out.getvalue()


def test_what_no_hash_can_see_is_declared(school: School) -> None:
    r = licence(school, title="Music")
    song = asset(school, r, kind="music", title="Theme")
    made = school.packaged(scorm())
    ware = ok(school.author("GET", f"/api/courses/{made['id']}"))
    step = (ware["published"] or ware["draft"])["steps"][0]
    path = f"/api/assets/{song}/uses"
    said = ok(school.media("POST", path, json={"courseware_id": step["courseware_id"]}), 201)["id"]
    again = ok(school.media("POST", path, json={"courseware_id": step["courseware_id"]}), 201)["id"]
    assert again == said
    (use,) = uses(school, r)["uses"]
    assert (use["id"], use["declared"]) == (made["id"], [said])
    ok(school.media("DELETE", f"/api/asset-uses/{said}"), 204)
    assert uses(school, r)["uses"] == []


def test_an_expired_asset_blocks_publishing(school: School) -> None:
    r, data = licence(school, 5), png()
    asset(school, r, data, title="Crane")
    course = school.save(school.course(), picture_step(school, data))
    expire(r)
    draft = course["draft"]
    path = f"/api/course-versions/{draft['id']}/publish"
    reply = school.author("POST", path, json={"row_version": draft["row_version"]})
    assert code(reply) == (409, "rights_expired")
    assert "Crane" in reply.json()["message"]
    renew(school, r, 100)
    school.publish_course(course)


def test_the_release_checklist_looks_at_the_rights(studio: Studio) -> None:
    p = studio.project()
    item, r, data = p["deliverables"][0], licence(studio, 200), png()
    asset(studio, r, data)
    body = {"code": "DOCK-1", "title": "Dock", "language": "en", "track": "general"}
    course = ok(studio.author("POST", "/api/courses", json=body), 201)["id"]
    draft = ok(studio.author("GET", f"/api/courses/{course}"))["draft"]
    doc = {k: draft[k] for k in ("title", "description", "language", "ordered", "row_version")}
    doc["steps"] = [picture_step(studio, data)]
    ok(studio.author("PUT", f"/api/course-versions/{draft['id']}", json=doc))
    link = {"title": item["title"], "course_id": course, "row_version": item["row_version"]}
    ok(studio.pm("PUT", f"/api/deliverables/{item['id']}", json=link), 204)
    build = studio.build(item["id"], kind="course", target_id=draft["id"])

    def look() -> dict[str, Any]:
        checks = ok(studio.qa("GET", f"/api/builds/{build}/release"))["checks"]
        return next(c for c in checks if c["code"] == "rights")

    assert (look()["automatic"], look()["state"]) == (True, "pass")
    expire(r)
    assert look()["state"] == "fail"
    assert "Forklift" in look()["evidence"]


def mails(org: str, template: str) -> int:
    ((n,),) = sql(
        "SELECT count(*) FROM core.mail_messages WHERE tenant_id = %s AND template = %s",
        org, template,
    )  # fmt: skip
    return int(n)


def remind(org: str, at: datetime) -> int:
    with session_scope(org, worker_engine()) as db:
        return rights.remind(db, at)


def test_the_warning_comes_once_for_every_step(school: School) -> None:
    ok(school.media("GET", "/api/assets"))  # so that somebody may renew it
    sql(
        "UPDATE core.users SET email = id || '@example.test' WHERE id IN"
        " (SELECT user_id FROM core.staff_assignments WHERE client_id = %s)",
        school.org,
    )
    start = utcnow().replace(hour=6, minute=30)  # noon in India
    r = licence(school)
    end = start + timedelta(days=61, hours=1)
    sql("UPDATE core.rights_records SET expires_at = %s WHERE id = %s", end, r)
    sent = [
        remind(school.org, start + timedelta(days=d)) for d in (0, 2, 3, 31, 32, 55, 56, 61, 62)
    ]
    assert sent == [0, 1, 0, 0, 1, 1, 0, 0, 1]
    assert mails(school.org, "rights_expiring") == 3
    assert mails(school.org, "rights_expired") == 1
    assert remind(school.org, start.replace(hour=20) + timedelta(days=70)) == 0  # at night
    # A new end date starts the warnings again.
    renew(school, r, 40)
    assert remind(school.org, start + timedelta(days=1)) == 1
    row = next(x for x in ok(school.media("GET", "/api/rights")) if x["id"] == r)
    assert row["row_version"] == 2  # a warning is not a change


def test_a_voice_needs_the_release_of_its_speaker(studio: Studio) -> None:
    from tests.integration.test_localisation import HINDI, Hub, spoken

    hub = Hub(studio)
    hub.approve_all(HINDI)
    ok(studio.author("POST", f"{hub.path}/voice", json={}))
    row = spoken(studio, hub, "bye")
    take = {
        "upload_id": studio.upload(studio.media, "audio", "bye.mp3", mp3()), "voice": "Speaker",
        "rights_id": licence(studio), "row_version": row["row_version"],
    }  # fmt: skip
    path = f"/api/voice-items/{row['id']}/recording"
    assert code(studio.media("PUT", path, json=take)) == (422, "voice_release_required")
    old = licence(studio, 1, kind="voice_release")
    expire(old)
    assert code(studio.media("PUT", path, json={**take, "rights_id": old})) == (
        409, "rights_expired",
    )  # fmt: skip
    release = licence(studio, 400, kind="voice_release")
    ok(studio.media("PUT", path, json={**take, "rights_id": release}), 204)
    (use,) = uses(studio, release)["uses"]
    assert (use["kind"], use["title"]) == ("strings", "Dock")


def test_the_library_of_another_client_is_out_of_reach(school: School, client: Any) -> None:
    r = licence(school)
    mine = asset(school, r, png())
    other = School(client)
    assert ok(other.media("GET", "/api/assets")) == []
    assert ok(other.media("GET", "/api/rights-uses")) == []
    body = {"title": "x", "kind": "image", "rights_id": r, "row_version": 1}
    assert other.media("PUT", f"/api/assets/{mine}", json=body).status_code == 404
    path = f"/api/assets/{mine}/uses"
    assert other.media("POST", path, json={"video_id": mine}).status_code == 404
    new = {"title": "x", "kind": "font", "rights_id": r}
    assert code(other.media("POST", "/api/assets", json=new)) == (422, "rights_required")
