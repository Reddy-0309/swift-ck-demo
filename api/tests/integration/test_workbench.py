"""P5.5: from classroom material to drafts, over HTTP and through the worker."""

from __future__ import annotations

import io
import json
import time
from typing import Any

import httpx
import psycopg
import pytest

from app.adapters import llm
from app.core.config import get_settings
from tests.studio import Studio, sql
from tests.team import MANUAL, code, ok, run_jobs

TWO = MANUAL + "\n# Shift handover\n1. Fill in the log sheet LG-3.\n2. Greet the next team.\n"


def convert(studio: Studio, source: str, **body: Any) -> dict[str, Any]:
    made = ok(studio.author("POST", "/api/conversions", json={"source_id": source, **body}), 201)
    run_jobs(studio.org)
    return look(studio, made["id"])


def look(studio: Studio, conversion: str) -> dict[str, Any]:
    out: dict[str, Any] = ok(studio.author("GET", f"/api/conversions/{conversion}"))
    return out


def of(c: dict[str, Any], kind: str) -> list[dict[str, Any]]:
    return [x for x in c["entries"] if x["kind"] == kind]


def put(studio: Studio, item: dict[str, Any], state: str) -> httpx.Response:
    body = {"state": state, "row_version": item["row_version"]}
    return studio.author("PUT", f"/api/conversion-items/{item['id']}/state", json=body)


def accept_all(studio: Studio, c: dict[str, Any]) -> dict[str, Any]:
    for m in of(c, "module"):
        body = {"module_id": m["id"]}
        ok(studio.author("POST", f"/api/conversions/{c['id']}/accept", json=body), 204)
    return look(studio, c["id"])


def export(studio: Studio, c: dict[str, Any], **body: Any) -> httpx.Response:
    full = {"kind": "course", "code": "PUMP-1", "title": "Pumps", "row_version": c["row_version"]}
    return studio.author("POST", f"/api/conversions/{c['id']}/export", json={**full, **body})


def test_every_proposal_points_at_the_document(studio: Studio) -> None:
    c = convert(studio, studio.source(TWO))
    assert (c["status"], c["engine"]) == ("ready", "workbench-1")
    assert [x["content"]["text"] for x in of(c, "module")] == ["Pump restart", "Shift handover"]
    assert {x["kind"] for x in c["entries"]} == {"module", "objective", "scene"}
    assert all(x["excerpt"] and x["excerpt"] in TWO and x["page"] for x in c["entries"])
    assert all(x["state"] == "proposed" for x in c["entries"])
    lines = [line for x in of(c, "scene") for line in x["content"]["lines"]]
    assert ("prohibition", "Never bypass the interlock.") in {(x["type"], x["text"]) for x in lines}


def test_gaps_name_what_a_learner_would_miss(studio: Studio) -> None:
    c = convert(studio, studio.source("# Boiler\nWarning: Hot surface.\nIt may be loud."))
    gaps = [x["content"]["text"] for x in of(c, "gap")]
    assert "No steps in this part: Boiler" in gaps
    assert "The text names a hazard, but not whom to call" in gaps


def test_questions_use_only_the_documents_own_steps(studio: Studio) -> None:
    text = "# Start\n" + "".join(f"{n}. Do thing number {n}.\n" for n in range(1, 7))
    c = convert(studio, studio.source(text))
    asked = [x["content"]["question"] for x in of(c, "question")]
    assert len(asked) == 3
    for q in asked:
        assert sum(x["right"] for x in q["choices"]) == 1
        assert all(x["text"] in text for x in q["choices"])
    first = next(x["text"] for x in asked[0]["choices"] if x["right"])
    assert "Do thing number 1." in asked[0]["prompt"] and first == "Do thing number 2."


def test_items_are_accepted_edited_or_rejected(studio: Studio) -> None:
    c = convert(studio, studio.source())
    scene, objective = of(c, "scene")[0], of(c, "objective")[0]
    assert code(export(studio, c)) == (409, "undecided")
    ok(put(studio, scene, "accepted"), 204)
    assert code(put(studio, scene, "rejected")) == (409, "stale")
    ok(put(studio, objective, "rejected"), 204)
    # New words need a new decision.
    now = of(look(studio, c["id"]), "scene")[0]
    assert (now["state"], now["decided_by"]) == ("accepted", "Demo instructional_designer")
    content = {**now["content"], "narration": "Listen first."}
    body = {"content": content, "row_version": now["row_version"]}
    ok(studio.author("PUT", f"/api/conversion-items/{now['id']}", json=body), 204)
    now = of(look(studio, c["id"]), "scene")[0]
    assert (now["state"], now["origin"], now["decided_by"]) == ("proposed", "edited", None)
    assert now["excerpt"] == scene["excerpt"]


def test_what_has_no_source_cannot_go_on(studio: Studio) -> None:
    c = convert(studio, studio.source())
    module = of(c, "module")[0]
    path = f"/api/conversions/{c['id']}/items"
    scene = {"text": "Extra", "lines": [{"type": "note", "text": "I believe this is so."}]}
    own = {"kind": "scene", "module_id": module["id"], "content": scene}
    made = ok(studio.author("POST", path, json=own), 201)["id"]
    c = accept_all(studio, c)
    mine = next(x for x in c["entries"] if x["id"] == made)
    assert (mine["state"], mine["excerpt"]) == ("proposed", None)
    assert code(put(studio, mine, "accepted")) == (422, "uncited")
    assert code(export(studio, c)) == (409, "undecided")
    with pytest.raises(psycopg.errors.CheckViolation, match="accepted_is_cited"):
        sql("UPDATE core.conversion_items SET state = 'accepted', decided_by_ref = 'r'"
            " WHERE id = %s", made)  # fmt: skip
    # A place outside the document is no source.
    wrong = {"content": scene, "cite": {"page": 9, "start": 0, "end": 5}, "row_version": 1}
    r = studio.author("PUT", f"/api/conversion-items/{made}", json=wrong)
    assert code(r) == (422, "invalid_citation")
    right = {**wrong, "cite": {"page": 1, "start": 0, "end": 14}}
    ok(studio.author("PUT", f"/api/conversion-items/{made}", json=right), 204)
    mine = next(x for x in look(studio, c["id"])["entries"] if x["id"] == made)
    assert mine["excerpt"] == MANUAL[:14]
    ok(put(studio, mine, "accepted"), 204)
    ok(export(studio, look(studio, c["id"])), 201)


def test_export_makes_a_course_draft_and_publishes_nothing(studio: Studio) -> None:
    text = "# Start\n" + "".join(f"{n}. Do thing number {n}.\n" for n in range(1, 7))
    c = accept_all(studio, convert(studio, studio.source(text)))
    (made,) = ok(export(studio, c), 201)
    course = ok(studio.author("GET", f"/api/courses/{made['id']}"))
    assert sql("SELECT state FROM core.course_versions WHERE course_id = %s", made["id"]) == [
        ("draft",)
    ]
    steps = course["draft"]["steps"]
    assert [x["body"]["kind"] for x in steps] == ["lesson", "quiz"]
    words = json.dumps(steps[0]["body"])
    assert "Do thing number 6." in words
    assert "Carry out: Start" in course["draft"]["description"]
    # Closed afterwards.
    c = look(studio, c["id"])
    assert (c["status"], c["exported"][0]["id"]) == ("exported", made["id"])
    assert code(put(studio, c["entries"][0], "rejected")) == (409, "conversion_closed")
    assert code(export(studio, c)) == (409, "conversion_closed")


def test_export_makes_guide_drafts_that_still_need_every_review(studio: Studio) -> None:
    c = accept_all(studio, convert(studio, studio.source(TWO)))
    made = ok(export(studio, c, kind="guide", code=None, title=None), 201)
    assert [x["title"] for x in made] == ["Pump restart", "Shift handover"]
    guide = ok(studio.author("GET", f"/api/guides/{made[0]['id']}"))
    v = studio.version(guide["versions"][0]["id"])
    assert v["state"] == "draft"
    assert [(b["type"], b["text"]) for b in v["blocks"]][2:4] == [
        ("warning", "Hot surface above 60 °C."), ("prohibition", "Never bypass the interlock."),
    ]  # fmt: skip
    assert all(b["excerpt"] for b in v["blocks"])
    assert sql("SELECT count(*) FROM core.guide_versions WHERE tenant_id = %s AND state <> 'draft'",
               studio.org) == [(0,)]  # fmt: skip


def test_a_large_deck_is_drafted_by_the_worker(studio: Studio) -> None:
    from pptx import Presentation

    deck = Presentation()
    for n in range(300):
        slide = deck.slides.add_slide(deck.slide_layouts[1])
        slide.shapes.title.text = f"Topic {n}"
        slide.placeholders[1].text = "\n".join(
            f"{i}. Turn valve {n}-{i} to the closed position." for i in range(1, 5)
        )
    out = io.BytesIO()
    deck.save(out)
    upload = studio.upload(studio.author, "document", "deck.pptx", out.getvalue())
    body = {"upload_id": upload, "title": "Deck", "language": "en"}
    source = ok(studio.author("POST", "/api/sources", json=body), 201)["id"]
    run_jobs(studio.org)
    began = time.monotonic()
    made = ok(studio.author("POST", "/api/conversions", json={"source_id": source}), 201)["id"]
    assert time.monotonic() - began < 2  # the request only puts it in the queue
    assert look(studio, made)["status"] == "queued"
    twice = studio.author("POST", "/api/conversions", json={"source_id": source})
    assert code(twice) == (409, "extraction_running")
    run_jobs(studio.org)
    c = look(studio, made)
    assert c["status"] == "ready"
    pages = {x["page"] for x in c["entries"]}
    assert len(pages) >= 250 or any(w["kind"] == "document_too_long" for w in c["warnings"])


def test_a_model_can_only_propose_what_the_text_supports(
    studio: Studio, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "llm_url", "http://model.test")
    monkeypatch.setattr(get_settings(), "llm_model", "m")
    answer = {
        "objectives": [
            {"page": 1, "excerpt": "Close valve V-12.", "text": "Close the right valve"},
            {"page": 1, "excerpt": "Open valve V-99.", "text": "Invented"},
        ],
        "questions": [
            {"page": 1, "excerpt": "Wait 5 minutes.", "text": "How long do you wait?",
             "choices": ["5 minutes", "1 hour"], "right": 0},
            {"page": 1, "excerpt": "Wait 5 minutes.", "text": "Broken", "choices": ["a", "b"],
             "right": 5},
        ],
        "gaps": [],
    }  # fmt: skip

    def post(url: str, **_: Any) -> httpx.Response:
        content = {"message": {"content": json.dumps(answer)}}
        return httpx.Response(200, json=content, request=httpx.Request("POST", url))

    monkeypatch.setattr(llm.httpx, "post", post)
    c = convert(studio, studio.source(), engine="model")
    assert (c["engine"], c["model"]) == ("ollama", "m")
    assert [x["content"]["text"] for x in of(c, "objective")] == ["Close the right valve"]
    assert [x["content"]["question"]["prompt"] for x in of(c, "question")] == [
        "How long do you wait?"
    ]
    assert {"excerpt_not_found", "question_not_usable"} <= {w["kind"] for w in c["warnings"]}


def test_without_a_model_the_rules_do_the_work(studio: Studio) -> None:
    c = convert(studio, studio.source(), engine="model")
    assert (c["status"], c["engine"], c["model"]) == ("ready", "workbench-1", None)
    assert "model_unavailable" in {w["kind"] for w in c["warnings"]}


def test_only_designers_of_this_client_see_it(studio: Studio, client: Any) -> None:
    c = convert(studio, studio.source())
    path = f"/api/conversions/{c['id']}"
    assert studio.reviewer("GET", path).status_code == 403
    assert studio.sme("GET", path).status_code == 403
    other = Studio(client)
    assert other.author("GET", path).status_code == 404
    item = c["entries"][0]
    assert put(other, item, "accepted").status_code == 404
    assert ok(other.author("GET", "/api/conversions")) == []
