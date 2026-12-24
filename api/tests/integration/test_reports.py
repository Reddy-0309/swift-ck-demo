"""P6.3: the quarterly report as a tagged PDF and as a table."""

from __future__ import annotations

import csv
import ctypes
import io
import re
from datetime import UTC, date, datetime
from typing import Any

import httpx
import pypdfium2
import pypdfium2.raw as raw
import pytest

from app.core.capabilities import capabilities
from app.core.db import session_scope, worker_engine
from app.jobs import tasks
from app.schemas import impact as s
from app.services.impact import definitions, document, publishing
from tests.conftest import make_org, make_user
from tests.integration.test_impact import mid_quarter, quiz, report, survey, take, yesterday
from tests.school import School, lesson
from tests.studio import sql
from tests.team import audit_of, code, ok, run_jobs

__all__ = ["mid_quarter"]
QUARTER = "2026-Q4"


def text_of(pdf: bytes) -> str:
    pages = pypdfium2.PdfDocument(pdf)
    return " ".join("\n".join(p.get_textpage().get_text_bounded() for p in pages).split())


def tags_of(pdf: bytes) -> set[str]:
    """The kinds of structure a screen reader can use, from every page."""
    doc, found = pypdfium2.PdfDocument(pdf), set()

    def walk(element: Any) -> None:
        size = raw.FPDF_StructElement_GetType(element, None, 0)
        view = (ctypes.c_char * size)()
        raw.FPDF_StructElement_GetType(element, view, size)
        found.add(bytes(view).decode("utf-16-le").rstrip("\0"))
        for i in range(raw.FPDF_StructElement_CountChildren(element)):
            if child := raw.FPDF_StructElement_GetChildAtIndex(element, i):
                walk(child)

    for page in doc:
        tree = raw.FPDF_StructTree_GetForPage(page)
        for i in range(raw.FPDF_StructTree_CountChildren(tree)):
            walk(raw.FPDF_StructTree_GetChildAtIndex(tree, i))
        raw.FPDF_StructTree_Close(tree)
    return found


def taught(school: School) -> dict[str, Any]:
    course = school.live(quiz(school, "Now", "before"), lesson(), quiz(school, "Then", "after"))
    survey(school, course)
    for n in range(6):
        c = school.learner(department="Hub" if n else "Office")
        school.enrol(course, c)
        take(school, c, course, 0, n % 2)
        ok(c("POST", f"{school.step(c, course, 1)}/done"), 204)
        take(school, c, course, 2, 2)
    yesterday(school.org)
    return course


def make(school: School, quarter: str) -> bytes:
    made = ok(school.lead("POST", "/api/impact/reports", json={"quarter": quarter}), 201)["id"]
    run_jobs(school.org)
    url = ok(school.lead("POST", f"/api/impact/reports/{made}/link"))["url"]
    return httpx.get(url).content


def rows_of(text: str) -> list[dict[str, str]]:
    return list(csv.DictReader(io.StringIO(text.removeprefix("\ufeff"))))


def test_the_pdf_and_the_table_show_the_figures_of_the_screen(school: School) -> None:
    course = taught(school)
    seen = report(school, course)
    pdf = make(school, seen["quarter"])
    text = text_of(pdf)
    assert (seen["started"], seen["completed"]) == (6, 6)
    assert "Started 6" in text and "Completed 6" in text
    gain = seen["gain"]
    assert f"Average before {gain['before']}%" in text
    assert f"Average after {gain['after']}%" in text
    # Method, sample size and limits.
    assert "There is no comparison group" in text
    assert f"People {gain['people']}" in text
    assert "fewer than 5 people" in text
    for name in ("period", "hidden", "started", "gain", "kpis"):
        assert " ".join(definitions.texts(5, name)[name].split()) in text
    # The one person in the office is hidden here too.
    assert [d["people"] for d in seen["departments"]] == [None, None]
    assert "Hub hidden" in text and "Office hidden" in text

    body = {"quarter": seen["quarter"]}
    out = ok(school.lead("POST", "/api/impact/table", json=body))
    assert out["filename"] == f"training-figures-{seen['quarter']}.csv"
    table = {(r["level"], r["about"], r["figure"]): r["value"] for r in rows_of(out["text"])}
    assert table["course", "", "started"] == "6"
    assert table["course", "Office", "completed"] == "hidden"
    assert table["learning", "before and after", "after, percent"] == str(gain["after"])
    assert len(audit_of(school.org, "report.downloaded")) == 1
    assert len(audit_of(school.org, "report.exported")) == 1


LANGUAGES = {
    "en": "Damaged parcels",
    "kn": "ಸುರಕ್ಷಿತ ಪಿಕಪ್ ಕ್ಷೇತ್ರ",
    "hi": "सुरक्षित क्षेत्र की जाँच",
    "mr": "सुरक्षित क्षेत्राची तपासणी",
    "ta": "பாதுகாப்பு கொடுக்கும் முறை",
    "te": "భద్రత క్షేత్రం పరిశీలన",
    "ml": "സുരക്ഷ പരിശോധന ക്ഷേത്രം",
    "bn": "নিরাপত্তা ক্ষেত্র পরীক্ষা",
    "ar": "سلامة العمل في المستودع",
}


def contents(title: str, language: str, **more: Any) -> document.Contents:
    texts = definitions.texts(5, *definitions.TEXTS)
    course = s.CourseReport.model_validate(
        {
            "id": "00000000-0000-0000-0000-000000000001", "title": title, "language": language,
            "quarter": QUARTER, "started": 9, "completed": None, "departments": [], "survey": [],
            "gain": {"people": 0, "before": None, "after": None}, "items": [], "observed": [],
            "transfer": {"guides": 0, "people": 0, "used_before": 0, "used_after": 0},
            "kpis": [], "minimum": 5, "definitions": texts, **more,
        }
    )  # fmt: skip
    overview = s.ImpactOverview.model_validate(
        {
            "quarter": QUARTER, "quarters": [QUARTER], "until": "2026-12-23", "answered": 1,
            "unanswered": 0, "needs": [], "minimum": 5, "definitions": texts,
            "courses": [{"id": course.id, "title": title, "language": language, "started": 9,
                         "completed": None, "rating": None, "gain": -3}],
        }
    )  # fmt: skip
    return document.Contents("Org", date(2026, 12, 24), date(2026, 10, 1), overview, [course])


@pytest.mark.parametrize("language", LANGUAGES)
def test_the_pdf_is_tagged_and_every_language_can_be_read_back(language: str) -> None:
    title = LANGUAGES[language]
    pdf = document.render(contents(title, language))
    assert b"pdfuaid:part>1<" in pdf.replace(b" ", b"")
    assert {"H1", "H2", "P", "Table", "TR", "TH", "TD"} <= tags_of(pdf)
    text = text_of(pdf)
    if language == "ar":
        # Readers give back the lam-alef ligature in either order.
        text = text.replace("\u0627\u0644", "\u0644\u0627")
        title = title.replace("\u0627\u0644", "\u0644\u0627")
    # This reader guesses where spaces are, and misses one after some Malayalam letters.
    assert title.replace(" ", "") in text.replace(" ", "")
    assert "\ufffd" not in text and "\0" not in text


def test_client_text_is_never_read_as_markup() -> None:
    title = '#panic("x") *bold* $x$ #sys.version = @nobody \\ <label> "quoted"'
    assert title in text_of(document.render(contents(title, "en")))


def test_a_business_figure_with_gaps_and_a_negative_value() -> None:
    values = [{"month": f"2026-{m:02}-01", "value": v} for m, v in ((1, -2.5), (2, 0), (5, 4))]
    kpi = {"name": "=Claims", "unit": "%", "better": "down", "values": values}
    found = contents("Pump", "en", kpis=[kpi])
    text = text_of(document.render(found))
    assert re.search(r"2026-01 [-−]2.5 2026-02 0", text) and "2026-05 4" in text
    [low, *_] = [r for r in rows_of(document.table(found)) if r["level"] == "results"]
    # The number stays a number. The words could be a formula, so they do not.
    assert (low["about"], low["value"]) == ("'=Claims (%)", "-2.5")


@pytest.mark.parametrize("start", ["=", "+", "-", "@", "\t", "\r", "＝", " ="])
def test_no_text_in_the_table_starts_a_formula(start: str) -> None:
    out = document.table(contents(f'{start}HYPERLINK("http://x")', "en"))
    titles = {r["course"] for r in rows_of(out)} - {""}
    assert titles and all(t.startswith("'") for t in titles)


def test_asking_twice_makes_one_report(school: School) -> None:
    quarter = ok(school.lead("GET", "/api/impact"))["quarter"]
    body = {"quarter": quarter}
    first = ok(school.lead("POST", "/api/impact/reports", json=body), 201)["id"]
    assert ok(school.lead("POST", "/api/impact/reports", json=body), 201)["id"] == first
    [waiting] = ok(school.lead("GET", "/api/impact/reports"))
    assert (waiting["state"], waiting["size"]) == ("waiting", None)
    assert school.lead("POST", f"/api/impact/reports/{first}/link").status_code == 404
    sql("UPDATE core.reports SET created_at = now() - interval '2 hours' WHERE id = %s", first)
    assert ok(school.lead("GET", "/api/impact/reports"))[0]["state"] == "late"
    run_jobs(school.org)
    [ready] = ok(school.lead("GET", "/api/impact/reports"))
    assert ready["state"] == "ready" and ready["size"] > 1000
    bad = school.lead("POST", "/api/impact/reports", json={"quarter": "2019-Q1"})
    assert code(bad) == (422, "unknown_quarter")


def test_the_scheduled_report_is_made_and_sent_once(school: School) -> None:
    def due(now: datetime) -> bool:
        with session_scope(school.org, worker_engine()) as db:
            return publishing.make_due(db, now)

    start = datetime(2026, 10, 2, 9, tzinfo=UTC)
    assert due(start) is False  # nobody waits for it
    people = ok(school.lead("GET", "/api/impact/readers"))
    lead = next(p for p in people if p["user_id"] == str(school.lead.user.id))
    assert all(not p["chosen"] for p in people)
    wrong = {"user_ids": [str(school.learner().user.id)]}
    refused = school.lead("PUT", "/api/impact/readers", json=wrong)
    assert code(refused) == (422, "not_a_reader")
    ok(school.lead("PUT", "/api/impact/readers", json={"user_ids": [lead["user_id"]]}), 204)
    sql("UPDATE core.users SET email = 'lead@example.test' WHERE id = %s", lead["user_id"])
    assert due(datetime(2026, 11, 20, 9, tzinfo=UTC)) is False  # too late for this quarter
    assert [due(start), due(start)] == [True, False]
    [made] = ok(school.lead("GET", "/api/impact/reports"))
    for _ in range(2):  # a job may run twice
        tasks.make_report(school.org, made["id"])
    [made] = ok(school.lead("GET", "/api/impact/reports"))
    assert (made["quarter"], made["scheduled"], made["state"]) == ("2026-Q3", True, "ready")
    count = "SELECT count(*) FROM core.mail_messages WHERE template = 'report_ready'"
    assert sql(f"{count} AND tenant_id = %s", school.org)[0][0] == 1


def test_only_people_who_may_export_get_a_file(school: School, client: Any) -> None:
    pdf_of = ok(school.lead("GET", "/api/impact"))["quarter"]
    made = ok(school.lead("POST", "/api/impact/reports", json={"quarter": pdf_of}), 201)["id"]
    run_jobs(school.org)
    assert "report.export" not in capabilities(["worker"])
    learner = school.learner()
    for method, path in (
        ("GET", "/api/impact/reports"),
        ("POST", f"/api/impact/reports/{made}/link"),
        ("GET", "/api/impact/readers"),
    ):
        assert learner(method, path).status_code == 403
    stranger = client()
    stranger.sign_in(make_user(make_org(), "learning_lead"))
    assert stranger("POST", f"/api/impact/reports/{made}/link").status_code == 404
    assert ok(stranger("GET", "/api/impact/reports")) == []
