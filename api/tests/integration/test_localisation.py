"""P5.6 over HTTP: strings, glossary, files, subtitles, cultural check and voice-over."""

from __future__ import annotations

from typing import Any

import httpx
import psycopg
import pytest

from tests.conftest import Client
from tests.school import LESSON
from tests.studio import Studio, sql
from tests.team import code, ok

PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 64
ROWS = [
    ("intro", "Start", "Close valve V-12 and wait 5 minutes."),
    ("warn", "Start", "Never touch the hot surface above 60 °C."),
    ("bye", "End", "Thank you."),
]
HINDI = {
    "intro": "वाल्व V-12 बंद करें और 5 मिनट रुकें।",
    "warn": "60 °C से अधिक गर्म सतह को कभी न छुएँ।",
    "bye": "धन्यवाद।",
}
CULTURE = ("images", "colours", "gestures", "names", "formality", "units_dates", "religion", "law")


def as_csv(rows: list[tuple[str, str, str]]) -> str:
    return "key,context,text\n" + "".join(f"{k},{c},{t}\n" for k, c, t in rows)


class Hub:
    """One table and its Hindi."""

    def __init__(self, studio: Studio, **body: Any) -> None:
        self.s = studio
        full = {
            "title": "Dock", "kind": "manual", "source_language": "en", "languages": ["hi"],
            "csv": as_csv(ROWS), **body,
        }  # fmt: skip
        self.id = ok(studio.author("POST", "/api/string-tables", json=full), 201)["id"]
        self.path = f"/api/string-tables/{self.id}/hi"

    def look(self, who: Client | None = None) -> dict[str, Any]:
        out: dict[str, Any] = ok((who or self.s.author)("GET", self.path))
        return out

    def row(self, key: str) -> dict[str, Any]:
        return next(x for x in self.look()["strings"] if x["key"] == key)

    def save(self, key: str, text: str, who: Client | None = None) -> httpx.Response:
        row = self.row(key)
        body = {"text": text, "row_version": row["row_version"]}
        return (who or self.s.author)("PUT", f"/api/strings/{row['id']}/hi", json=body)

    def write(self, texts: dict[str, str]) -> None:
        for key, text in texts.items():
            ok(self.save(key, text), 204)

    def submit(self) -> dict[str, int]:
        out: dict[str, int] = ok(self.s.author("POST", f"{self.path}/submit", json={}))
        return out

    def decide(self, who: Client | None = None, **body: Any) -> httpx.Response:
        return (who or self.s.bilingual)(
            "POST", f"{self.path}/decision", json={"approve": True, **body}
        )

    def approve_all(self, texts: dict[str, str]) -> None:
        self.write(texts)
        self.submit()
        ok(self.decide())

    def culture(self) -> None:
        for c in CULTURE:
            ok(self.s.bilingual("PUT", f"{self.path}/culture/{c}", json={"state": "ok"}), 204)

    def states(self) -> dict[str, str]:
        return {x["key"]: x["state"] for x in self.look()["strings"]}

    def file(self, kind: str) -> str:
        out: str = ok(self.s.author("GET", f"{self.path}/file?format={kind}"))["text"]
        return out

    def load(self, kind: str, text: str, who: Client | None = None) -> httpx.Response:
        body = {"format": kind, "text": text}
        return (who or self.s.author)("POST", f"{self.path}/file", json=body)


def term(studio: Studio, word: str, translation: str, *, lock: bool = True) -> str:
    body = {"source_language": "en", "language": "hi", "term": word, "translation": translation}
    made = ok(studio.author("POST", "/api/glossary", json=body), 201)["id"]
    if lock:
        body2 = {"locked": True, "row_version": 1}
        ok(studio.bilingual("PUT", f"/api/glossary/{made}/lock", json=body2), 204)
    return str(made)


def test_a_string_goes_through_its_states(studio: Studio) -> None:
    hub = Hub(studio)
    assert set(hub.states().values()) == {"not_started"}
    hub.write({"intro": HINDI["intro"], "bye": HINDI["bye"]})
    assert hub.states() == {"intro": "in_progress", "warn": "not_started", "bye": "in_progress"}
    assert hub.submit() == {"moved": 2, "blocked": 0}
    # A designer has no right to approve. Nor may a reviewer approve their own.
    assert hub.decide(studio.author).status_code == 403
    ok(hub.save("warn", HINDI["warn"], studio.bilingual), 204)
    ok(studio.bilingual("POST", f"{hub.path}/submit", json={}))
    warn = hub.row("warn")["id"]
    assert code(hub.decide(ids=[warn])) == (403, "own_work")
    # The rest is approved, and the own one stays.
    assert ok(hub.decide()) == {"moved": 2, "blocked": 1}
    assert hub.states() == {"intro": "approved", "warn": "in_review", "bye": "approved"}
    assert code(hub.decide(studio.bilingual_kn, ids=[warn])) == (403, "not_qualified")
    back = {"approve": False, "ids": [warn]}
    assert hub.decide(**back).status_code == 422  # a reason is needed
    ok(hub.decide(**back, note="Too formal"))
    assert (hub.row("warn")["state"], hub.row("warn")["note"]) == ("in_progress", "Too formal")
    listed = ok(studio.author("GET", "/api/string-tables"))[0]
    assert listed["languages"][0] == {
        "language": "hi", "not_started": 0, "in_progress": 1, "in_review": 0, "approved": 2,
        "outdated": 0, "course_id": None,
    }  # fmt: skip
    with pytest.raises(psycopg.errors.CheckViolation, match="not_self_approved"):
        sql("UPDATE core.string_translations SET reviewed_by_ref = translator_refs[1]"
            " WHERE state = 'approved' AND tenant_id = %s", studio.org)  # fmt: skip


def test_a_changed_source_marks_only_its_own_string_outdated(studio: Studio) -> None:
    hub = Hub(studio)
    hub.approve_all(HINDI)
    path = f"/api/string-tables/{hub.id}/source"
    new = [("new", "Start", "Welcome."), ROWS[0], ("warn", "Start", "Never touch it."), ROWS[2]]
    out = ok(studio.author("PUT", path, json={"csv": as_csv(new)}))
    assert out == {"added": 1, "changed": 1, "removed": 0}
    assert hub.states() == {
        "new": "not_started", "intro": "approved", "warn": "outdated", "bye": "approved",
    }  # fmt: skip
    assert hub.row("warn")["old_source"] == ROWS[1][2]
    # Taking the change back brings the approved words back.
    ok(studio.author("PUT", path, json={"csv": as_csv(ROWS)}))
    assert hub.states() == dict.fromkeys(("intro", "warn", "bye"), "approved")


def test_the_locked_glossary_blocks_approval(studio: Studio) -> None:
    hub = Hub(studio)
    made = term(studio, "valve", "कपाट")
    term(studio, "wait", "प्रतीक्षा", lock=False)  # only a proposal
    hub.write(HINDI)
    (problem,) = hub.row("intro")["problems"]
    assert problem == {"code": "term_missing", "expected": ["valve", "कपाट"], "found": []}
    hub.submit()
    intro = hub.row("intro")["id"]
    assert code(hub.decide(ids=[intro])) == (422, "term_missing")
    assert ok(hub.decide()) == {"moved": 2, "blocked": 1}
    # Nobody changes a locked term, and the writer cannot lock their own.
    changed = {
        "source_language": "en", "language": "hi", "term": "valve", "translation": "वाल्व",
        "row_version": 2,
    }  # fmt: skip
    assert code(studio.author("PUT", f"/api/glossary/{made}", json=changed)) == (409, "term_locked")
    assert code(studio.author("DELETE", f"/api/glossary/{made}?row_version=2")) == (
        409, "term_locked",
    )  # fmt: skip
    own = {**changed, "term": "dock", "row_version": 0}
    mine = ok(studio.bilingual("POST", "/api/glossary", json=own), 201)["id"]
    lock = {"locked": True, "row_version": 1}
    assert code(studio.bilingual("PUT", f"/api/glossary/{mine}/lock", json=lock)) == (
        403, "own_work",
    )  # fmt: skip
    ok(hub.save("intro", HINDI["intro"].replace("वाल्व", "कपाट")), 204)
    hub.submit()
    ok(hub.decide(ids=[intro]))


def test_a_changed_code_or_value_blocks_approval(studio: Studio) -> None:
    hub = Hub(studio)
    hub.write({**HINDI, "intro": HINDI["intro"].replace("V-12", "V-21")})
    hub.submit()
    row = hub.row("intro")
    assert row["problems"] == [{"code": "values_changed", "expected": ["V-12"], "found": ["V-21"]}]
    assert code(hub.decide(ids=[row["id"]])) == (422, "values_changed")


@pytest.mark.parametrize("kind", ["xliff", "csv"])
def test_a_file_comes_back_without_loss(studio: Studio, kind: str) -> None:
    hub = Hub(studio)
    hub.approve_all(HINDI)
    before = hub.look()
    same = ok(hub.load(kind, hub.file(kind)))
    assert same == {"changed": 0, "same": 3, "outdated": 0, "unknown": 0, "empty": 0}
    assert hub.look() == before  # the approvals too
    # Another person's file: new words need a new review.
    text = hub.file(kind).replace("धन्यवाद।", "शुक्रिया।")
    assert ok(hub.load(kind, text, studio.author2))["changed"] == 1
    row = hub.row("bye")
    assert (row["text"], row["state"], row["reviewed_by"]) == ("शुक्रिया।", "in_progress", None)


def test_a_file_cannot_bring_an_approval_or_touch_new_text(studio: Studio) -> None:
    hub = Hub(studio)
    text = (
        hub.file("xliff")
        .replace('<target state="new"></target>', '<target state="signed-off">धन्यवाद।</target>')
        .replace("<trans-unit ", '<trans-unit approved="yes" ')
    )
    ok(studio.author("PUT", f"/api/string-tables/{hub.id}/source", json={
        "csv": as_csv([ROWS[0], ("warn", "Start", "Something else."), ROWS[2]])}))  # fmt: skip
    out = ok(hub.load("xliff", text))
    assert (out["changed"], out["outdated"]) == (2, 1)
    assert hub.states() == {"intro": "in_progress", "warn": "not_started", "bye": "in_progress"}
    other = hub.file("xliff").replace('target-language="hi"', 'target-language="ar"')
    assert code(hub.load("xliff", other)) == (422, "wrong_language")
    assert code(hub.load("xliff", "<a/>")) == (422, "not_xliff_1_2")
    assert code(hub.load("csv", "a,b\n1,2")) == (422, "csv_columns")


def course(studio: Studio) -> tuple[str, dict[str, Any]]:
    body = {"code": "DOCK-1", "title": "Dock safety", "language": "en", "track": "general"}
    made = ok(studio.author("POST", "/api/courses", json=body), 201)["id"]
    write(studio, made, "Close valve V-12.", "Never touch it.")
    return made, ok(studio.author("GET", f"/api/courses/{made}"))["draft"]


def write(studio: Studio, course_id: str, *texts: str) -> None:
    draft = ok(studio.author("GET", f"/api/courses/{course_id}"))["draft"]
    old = draft["steps"][0]["key"] if draft["steps"] else None
    step = {
        "key": old, "title": "Read", "required": True, "minutes": 1,
        "body": {**LESSON, "blocks": [{"type": "text", "text": t} for t in texts]},
    }  # fmt: skip
    doc = {k: draft[k] for k in ("title", "description", "language", "ordered", "row_version")}
    ok(studio.author("PUT", f"/api/course-versions/{draft['id']}", json={**doc, "steps": [step]}))


def translate(hub: Hub, words: dict[str, str]) -> None:
    for x in hub.look()["strings"]:
        if x["state"] != "approved":
            ok(hub.save(x["key"], words[x["source"]]), 204)
    hub.submit()
    ok(hub.decide())


COURSE_HINDI = {
    "Dock safety": "डॉक सुरक्षा", "Read": "पढ़ें", "Close valve V-12.": "वाल्व V-12 बंद करें।",
    "Never touch it.": "इसे कभी न छुएँ।", "Close valve V-13.": "वाल्व V-13 बंद करें।",
}  # fmt: skip


def test_a_translated_course_becomes_a_draft_of_its_own(studio: Studio) -> None:
    source, _ = course(studio)
    hub = Hub(studio, kind="course", course_id=source, csv=None, source_language=None)
    apply = f"{hub.path}/apply"
    assert ok(studio.author("POST", apply)) == {"done": False, "course_id": None}
    translate(hub, COURSE_HINDI)
    assert code(studio.author("POST", apply)) == (409, "culture_open")
    hub.culture()
    made = ok(studio.author("POST", apply))["course_id"]
    out = ok(studio.author("GET", f"/api/courses/{made}"))
    draft = out["draft"]
    assert (draft["title"], draft["language"], draft["state"]) == ("डॉक सुरक्षा", "hi", "draft")
    assert [b["text"] for b in draft["steps"][0]["body"]["blocks"]] == [
        "वाल्व V-12 बंद करें।", "इसे कभी न छुएँ।",
    ]  # fmt: skip
    # The source changes. Nothing is applied until the new words are approved.
    write(studio, source, "Close valve V-13.", "Never touch it.")
    assert ok(studio.author("POST", apply))["done"] is False
    assert sorted(hub.states().values()) == ["approved", "approved", "approved", "outdated"]
    translate(hub, COURSE_HINDI)
    again = ok(studio.author("POST", apply))
    assert again == {"done": True, "course_id": made}
    new = ok(studio.author("GET", f"/api/courses/{made}"))["draft"]
    assert new["steps"][0]["key"] == draft["steps"][0]["key"]  # progress stays with the step
    assert new["steps"][0]["body"]["blocks"][0]["text"] == "वाल्व V-13 बंद करें।"


def test_the_translation_of_a_project_course_has_the_same_gates(studio: Studio) -> None:
    source, _ = course(studio)
    p = studio.project()
    item = p["deliverables"][0]
    link = {"title": item["title"], "course_id": source, "row_version": item["row_version"]}
    ok(studio.pm("PUT", f"/api/deliverables/{item['id']}", json=link), 204)
    hub = Hub(studio, kind="course", course_id=source, csv=None, source_language=None)
    translate(hub, COURSE_HINDI)
    hub.culture()
    made = ok(studio.author("POST", f"{hub.path}/apply"))["course_id"]
    items = studio.look(p["id"])["deliverables"]
    assert [x["course_id"] for x in items] == [source, made]
    draft = ok(studio.author("GET", f"/api/courses/{made}"))["draft"]
    body = {"row_version": draft["row_version"]}
    r = studio.author("POST", f"/api/course-versions/{draft['id']}/publish", json=body)
    assert code(r) == (409, "release_signoff_missing")


def test_subtitles_keep_their_times(studio: Studio) -> None:
    upload = studio.upload(studio.media, "image", "a.png", PNG)
    (row,) = sql(
        "INSERT INTO core.videos (id, tenant_id, title, upload_id, status, seconds, width, height,"
        " renditions, watermark, created_by_ref) VALUES (gen_random_uuid(), %s, 'Film', %s,"
        " 'ready', 60, 640, 360, '[]', false, 'r')"
        " RETURNING id", studio.org, upload,
    )  # fmt: skip
    video = str(row[0])
    vtt = "WEBVTT\n\n00:01.000 --> 00:02.500\nClose valve V-12.\n\n00:03.000 --> 00:04.000\nBye.\n"
    path = f"/api/videos/{video}/captions"
    assert ok(studio.author("PUT", path, json={"language": "en", "text": vtt}))["saved"]
    hub = Hub(studio, kind="captions", video_id=video, csv=None)
    hub.approve_all({"cues/0": "वाल्व V-12 बंद करें।", "cues/1": "अलविदा।"})
    assert "00:00:01,000 --> 00:00:02,500\nवाल्व V-12 बंद करें।" in hub.file("srt")
    hub.culture()
    assert ok(studio.author("POST", f"{hub.path}/apply")) == {"done": True, "course_id": None}
    (cues,) = sql(
        "SELECT cues FROM core.video_captions WHERE video_id = %s AND language = 'hi'", video
    )[0]
    assert cues[0] == {"start": 1.0, "end": 2.5, "text": "वाल्व V-12 बंद करें।"}


# ---------------------------------------------------------------------------- voice-over


def spoken(studio: Studio, hub: Hub, key: str) -> dict[str, Any]:
    return next(
        x
        for x in ok(studio.media("GET", "/api/voice-items"))
        if x["source"] == hub.row(key)["source"]
    )


def release(studio: Studio) -> str:
    body = {"title": "Voice", "holder": "Speaker", "licence": "Yes", "kind": "voice_release"}
    return str(ok(studio.media("POST", "/api/rights", json=body), 201)["id"])


def test_the_listening_check_covers_codes_units_and_hazards(studio: Studio) -> None:
    hub = Hub(studio)
    voice = f"{hub.path}/voice"
    hub.write(HINDI)
    assert ok(studio.author("POST", voice, json={})) == {"moved": 0, "blocked": 0}  # not approved
    hub.submit()
    ok(hub.decide())
    assert ok(studio.author("POST", voice, json={}))["moved"] == 3
    assert ok(studio.author("POST", voice, json={})) == {"moved": 0, "blocked": 3}
    intro, warn = spoken(studio, hub, "intro"), spoken(studio, hub, "warn")
    assert {(x["kind"], x["text"]) for x in intro["listen_for"]} == {
        ("words", HINDI["intro"]), ("code", "V-12"), ("value", "5 min"),
    }  # fmt: skip
    assert {x["kind"] for x in warn["listen_for"]} == {"words", "value", "hazard"}
    path = f"/api/voice-items/{warn['id']}"
    everything = ["words", "hazard", "value:60 °c"]
    early = {"ok": True, "heard": everything, "row_version": warn["row_version"]}
    assert code(studio.bilingual("PUT", f"{path}/check", json=early)) == (409, "not_recorded")
    upload = studio.upload(studio.media, "audio", "warn.mp3", b"ID3\x03" + b"\0" * 400)
    take = {
        "upload_id": upload,
        "rights_id": release(studio),
        "voice": "Demo voice",
        "row_version": warn["row_version"],
    }
    ok(studio.media("PUT", f"{path}/recording", json=take), 204)
    warn = spoken(studio, hub, "warn")
    for left_out in everything:
        body = {
            "ok": True, "heard": [x for x in everything if x != left_out],
            "row_version": warn["row_version"],
        }  # fmt: skip
        assert code(studio.bilingual("PUT", f"{path}/check", json=body)) == (422, "not_all_heard")
    done = {"ok": True, "heard": everything, "row_version": warn["row_version"]}
    assert code(studio.bilingual_kn("PUT", f"{path}/check", json=done)) == (403, "not_qualified")
    ok(studio.bilingual("PUT", f"{path}/check", json=done), 204)
    assert spoken(studio, hub, "warn")["state"] == "checked"
    with pytest.raises(psycopg.errors.CheckViolation, match="not_self_checked"):
        sql(
            "UPDATE core.voice_items SET checked_by_ref = recorded_by_ref WHERE id = %s", warn["id"]
        )


def test_a_new_wording_needs_a_new_recording(studio: Studio) -> None:
    hub = Hub(studio)
    hub.approve_all(HINDI)
    ok(studio.author("POST", f"{hub.path}/voice", json={}))
    old = spoken(studio, hub, "bye")
    hub.approve_all({"bye": "शुक्रिया।"})
    now = [x for x in ok(studio.media("GET", "/api/voice-items")) if x["id"] == old["id"]]
    assert now[0]["outdated"] is True
    upload = studio.upload(studio.media, "audio", "bye.mp3", b"ID3\x03" + b"\0" * 400)
    take = {
        "upload_id": upload,
        "rights_id": release(studio),
        "voice": "Demo",
        "row_version": old["row_version"],
    }
    r = studio.media("PUT", f"/api/voice-items/{old['id']}/recording", json=take)
    assert code(r) == (409, "voice_outdated")
    assert ok(studio.author("POST", f"{hub.path}/voice", json={}))["moved"] == 1


def test_the_strings_of_another_client_are_out_of_reach(studio: Studio, client: Any) -> None:
    hub = Hub(studio)
    made = term(studio, "valve", "वाल्व")
    entry = hub.row("intro")["id"]
    other = Studio(client)
    assert other.author("GET", hub.path).status_code == 404
    assert other.author("GET", f"{hub.path}/file").status_code == 404
    body = {"text": "x", "row_version": 0}
    assert other.author("PUT", f"/api/strings/{entry}/hi", json=body).status_code == 404
    assert other.author("DELETE", f"/api/glossary/{made}?row_version=2").status_code == 404
    for path in ("glossary", "string-tables", "voice-items"):
        assert ok(other.author("GET", f"/api/{path}")) == []
    assert studio.reviewer("GET", "/api/string-tables").status_code == 403
