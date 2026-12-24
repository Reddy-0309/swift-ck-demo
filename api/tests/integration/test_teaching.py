"""P4.4: quizzes, lessons, assignments, and who may see and grade them."""

from __future__ import annotations

import json
import re

import pytest

from tests.school import School, lesson
from tests.team import audit_of, code, ok

SINGLE = {
    "kind": "single", "prompt": "Which valve first?", "explanation": "It feeds the pump.",
    "choices": [{"text": "V-12", "right": True}, {"text": "V-13"}, {"text": "V-14"}],
}  # fmt: skip
MULTIPLE = {
    "kind": "multiple", "prompt": "What do you wear?", "points": 2,
    "choices": [{"text": "Gloves", "right": True}, {"text": "Goggles", "right": True},
                {"text": "Sandals"}],
}  # fmt: skip
NUMBER = {"kind": "number", "prompt": "How many bar?", "answer": 7.5, "tolerance": 0.5}
RIGHT = {"Which valve first?": ["V-12"], "What do you wear?": ["Gloves", "Goggles"]}


def quiz(school: School, *questions: dict, **body: object):  # type: ignore[no-untyped-def,type-arg]
    bank = school.bank(*(questions or (SINGLE, MULTIPLE, NUMBER)))
    course = school.live({"title": "Check", "bank_id": bank, "body": {"kind": "quiz", **body}})
    who = school.learner()
    school.enrol(course, who)
    return course, who, school.step(who, course)


def answers(asked: list, wrong: tuple[str, ...] = ()) -> dict:  # type: ignore[type-arg]
    out = []
    for q in asked:
        good = q["prompt"] not in wrong
        if q["kind"] == "number":
            out.append({"question_id": q["id"], "number": 7.2 if good else 99})
        else:
            right = RIGHT[q["prompt"]]
            ids = [c["id"] for c in q["choices"] if (c["text"] in right) == good]
            out.append({"question_id": q["id"], "choices": ids})
    return {"answers": out}


def test_the_server_decides_and_the_answers_stay_there(school) -> None:
    course, who, step = quiz(school, pass_percent=70)
    before = who("GET", step)
    started = who("POST", f"{step}/quiz")
    seen = school.seen(who, course)
    for text in (before.text, started.text, json.dumps(seen)):
        for secret in ("right", "answer", "explanation", "tolerance", "feeds the pump", "7.5"):
            assert secret not in text
    asked = started.json()["asked"]
    # A client that adds its own score is refused, not believed.
    r = who("POST", f"{step}/quiz/answers", json={**answers(asked), "score": 1})
    assert code(r) == (422, "invalid")
    done = ok(who("POST", f"{step}/quiz/answers", json=answers(asked, ("What do you wear?",))))
    assert (done["passed"], done["score"], done["results"]) == (False, 0.5, [])
    asked = ok(who("POST", f"{step}/quiz"))["asked"]
    done = ok(who("POST", f"{step}/quiz/answers", json=answers(asked)))
    assert (done["passed"], done["score"]) == (True, 1.0)
    assert {r["prompt"]: r["answer"] for r in done["results"]} == {
        "Which valve first?": "V-12", "What do you wear?": "Gloves\nGoggles",
        "How many bar?": "7.5",
    }  # fmt: skip
    assert school.seen(who, course)["status"] == "done"
    assert code(who("POST", f"{step}/quiz/answers", json={"answers": []})) == (
        409, "no_open_attempt",
    )  # fmt: skip


def test_the_number_of_attempts_is_limited(school) -> None:
    _, who, step = quiz(school, SINGLE, attempts=2, answers="when_done")
    for left in (1, 0):
        asked = ok(who("POST", f"{step}/quiz"))["asked"]
        done = ok(who("POST", f"{step}/quiz/answers", json=answers(asked, (SINGLE["prompt"],))))
        assert (done["passed"], done["attempts_left"]) == (False, left)
        assert bool(done["results"]) == (left == 0)
    assert code(who("POST", f"{step}/quiz")) == (409, "no_attempts_left")


def test_opening_a_quiz_again_shows_the_same_questions(school) -> None:
    """Otherwise a learner could reload until the easy ones come."""
    many = [{**SINGLE, "prompt": f"Question {chr(65 + i)}"} for i in range(12)]
    _, who, step = quiz(school, *many, draw=4)
    first = ok(who("POST", f"{step}/quiz"))
    assert len(first["asked"]) == first["questions"] == 4
    assert ok(who("POST", f"{step}/quiz")) == first == ok(who("GET", step))["quiz"]


def test_questions_and_choices_come_in_random_order(school) -> None:
    many = [{**SINGLE, "prompt": f"Question {chr(65 + i)}"} for i in range(8)]
    course, who, step = quiz(school, *many)
    orders, first_choices = set(), set()
    for person in (who, *(school.learner() for _ in range(5))):
        if person is not who:
            school.enrol(course, person)
        asked = ok(person("POST", f"{step}/quiz"))["asked"]
        orders.add(tuple(q["prompt"] for q in asked))
        first_choices |= {q["choices"][0]["text"] for q in asked}
    assert len(orders) > 1
    assert first_choices == {"V-12", "V-13", "V-14"}


def test_a_changed_bank_does_not_change_a_published_quiz(school) -> None:
    course, who, step = quiz(school, SINGLE)
    bank = course["published"]["steps"][0]["bank_id"]
    now = ok(school.lead("GET", f"/api/question-banks/{bank}"))
    body = {"title": "Bank", "language": "en", "questions": [NUMBER]}
    ok(school.lead("PUT", f"/api/question-banks/{bank}", json={**body, "row_version": 1}))
    stale = school.lead("PUT", f"/api/question-banks/{bank}", json={**body, "row_version": 1})
    assert code(stale) == (409, "stale")
    assert now["questions"][0]["prompt"] == SINGLE["prompt"]
    assert ok(who("POST", f"{step}/quiz"))["asked"][0]["prompt"] == SINGLE["prompt"]


@pytest.mark.parametrize(
    "question",
    [
        {**SINGLE, "choices": [{"text": "A", "right": True}, {"text": "B", "right": True}]},
        {**SINGLE, "choices": [{"text": "A"}, {"text": "B"}]},
        {**SINGLE, "choices": [{"text": "A", "right": True}]},
        {"kind": "number", "prompt": "x"},
    ],
)
def test_a_question_without_one_clear_answer_is_refused(question, school) -> None:
    body = {"title": "B", "language": "en", "questions": [question]}
    assert code(school.lead("POST", "/api/question-banks", json=body)) == (422, "invalid")


def test_lessons_and_links_hold_only_safe_content(school) -> None:
    for body in (
        {"kind": "link", "url": "javascript:alert(1)"},
        {"kind": "link", "url": "http://plain.test"},
        {"kind": "lesson", "blocks": [{"type": "html", "text": "<b>x</b>"}]},
        {"kind": "lesson", "blocks": [{"type": "image", "text": ""}]},
    ):
        draft = school.course()["draft"]
        step = {"title": "S", "body": body}
        r = school.lead(
            "PUT", f"/api/course-versions/{draft['id']}",
            json={"title": "T", "language": "en", "steps": [step], "row_version": 1},
        )  # fmt: skip
        assert code(r) == (422, "invalid")


# ---------------------------------------------------------------------------- assignments

ASSIGNMENT = {
    "kind": "assignment", "instructions": "Describe a safe restart.", "pass_percent": 60,
    "rubric": [{"title": "Order of steps", "points": 6}, {"title": "Warnings", "points": 4}],
}  # fmt: skip


@pytest.fixture
def classroom(school):  # type: ignore[no-untyped-def]
    course = school.live({"title": "Write", "body": ASSIGNMENT})
    learner, other = school.learner(display_name="Ravi"), school.learner(display_name="Meena")
    school.enrol(course, learner, other)
    teacher, stranger = (school.reader(None, "instructor") for _ in range(2))
    for c in (teacher, stranger):
        me = ok(c("GET", "/api/me"))
        c.user = type("U", (), {"id": me.get("id") or me["user"]["id"]})
    school.group("Batch A", [learner], [teacher])
    school.group("Batch B", [other], [stranger])
    return school, course, learner, other, teacher, stranger


def test_work_is_returned_and_then_passed(classroom) -> None:
    school, course, learner, _, teacher, _ = classroom
    step = school.step(learner, course)
    file = school.upload(learner, "work", "plan.pdf", b"%PDF-1.4\n%%EOF\n")
    ok(learner("POST", f"{step}/work", json={"text": "First V-12", "upload_id": file}), 204)
    again = learner("POST", f"{step}/work", json={"text": "more"})
    assert code(again) == (409, "already_submitted")
    [row] = ok(teacher("GET", "/api/submissions"))
    assert (row["learner"], row["text"], row["filename"]) == ("Ravi", "First V-12", "plan.pdf")
    assert re.search(r"response-content-disposition=attachment", row["file"], re.I)
    path = f"/api/submissions/{row['id']}/grade"
    for marks in ([7, 0], [5], [1, 1, 1]):
        r = teacher("POST", path, json={"marks": marks, "row_version": row["row_version"]})
        assert code(r) == (422, "bad_marks")
    body = {"marks": [3, 1], "feedback": "Say why.", "row_version": row["row_version"]}
    ok(teacher("POST", path, json=body), 204)
    assert teacher("POST", path, json=body).status_code == 409
    work = ok(learner("GET", step))["work"]
    assert (work["state"], work["feedback"], work["rubric"][0]["given"]) == (
        "returned", "Say why.", 3,
    )  # fmt: skip
    assert school.seen(learner, course)["status"] == "started"

    ok(learner("POST", f"{step}/work", json={"text": "Better"}), 204)
    [row] = ok(teacher("GET", "/api/submissions"))
    body = {"marks": [6, 3], "row_version": row["row_version"]}
    ok(teacher("POST", f"/api/submissions/{row['id']}/grade", json=body), 204)
    seen = school.seen(learner, course)
    assert (seen["status"], seen["content"][0]["best_score"]) == ("done", 0.9)
    assert len(ok(teacher("GET", "/api/submissions?graded=true"))) == 2
    assert audit_of(school.org, "submission.graded") == [
        {"result": "returned"},
        {"result": "passed"},
    ]


def test_an_instructor_sees_only_their_own_learners(classroom) -> None:
    school, course, learner, other, teacher, stranger = classroom
    for who in (learner, other):
        ok(who("POST", f"{school.step(who, course)}/work", json={"text": "x"}), 204)
    [mine] = ok(teacher("GET", "/api/submissions"))
    [theirs] = ok(stranger("GET", "/api/submissions"))
    assert (mine["learner"], theirs["learner"]) == ("Ravi", "Meena")
    body = {"marks": [6, 4], "row_version": 1}
    r = teacher("POST", f"/api/submissions/{theirs['id']}/grade", json=body)
    assert code(r) == (404, "not_found")
    assert code(learner("GET", "/api/submissions")) == (403, "missing_capability")


def test_nobody_grades_their_own_work(school) -> None:
    course = school.live({"title": "Write", "body": ASSIGNMENT})
    teacher = school.reader(None, "instructor")
    teacher.user = type("U", (), {"id": _id(teacher)})
    school.enrol(course, teacher)
    group = {"name": "G", "member_ids": [_id(teacher)], "teacher_ids": [_id(teacher)]}
    ok(school.lead("POST", "/api/groups", json=group), 201)
    ok(teacher("POST", f"{school.step(teacher, course)}/work", json={"text": "x"}), 204)
    assert ok(teacher("GET", "/api/submissions")) == []


def _id(c) -> str:  # type: ignore[no-untyped-def]
    me = ok(c("GET", "/api/me"))
    return str(me.get("id") or me["user"]["id"])


def test_another_persons_file_cannot_be_handed_in(classroom) -> None:
    school, course, learner, other, _, _ = classroom
    file = school.upload(other, "work", "plan.pdf", b"%PDF-1.4\n%%EOF\n")
    r = learner("POST", f"{school.step(learner, course)}/work", json={"upload_id": file})
    assert code(r) == (409, "upload_not_ready")


def test_a_step_opens_only_in_its_own_way(school) -> None:
    course = school.live(lesson("Read"))
    who = school.learner()
    school.enrol(course, who)
    step = school.step(who, course)
    for action, body in (("quiz", {}), ("work", {"text": "x"}), ("launch", {}), ("play", {})):
        assert code(who("POST", f"{step}/{action}", json=body)) == (404, "not_found")
