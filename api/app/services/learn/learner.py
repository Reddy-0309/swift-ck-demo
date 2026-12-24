"""What a signed-in learner sees and does. Always their own enrolment, never an id they send."""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field

from app.adapters.storage import private_storage
from app.core import audit
from app.core.db import TenantSession
from app.core.errors import Conflict, Forbidden, NotFound
from app.core.principal import Principal
from app.core.security import utcnow
from app.models import (
    Course,
    CourseStep,
    CourseVersion,
    Courseware,
    Enrolment,
    LaunchSession,
    StepAttempt,
    StepProgress,
    Submission,
)
from app.repositories import learn as repo
from app.repositories import ops
from app.schemas import learn as s
from app.services.impact import team
from app.services.knowledge import delivery
from app.services.learn import (
    courseware,
    enrolment,
    graph,
    progress,
    questions,
    training,
    videos,
)


@dataclass
class Mine:
    """Everything about one person's learning, read once."""

    who: Principal
    enrolments: dict[uuid.UUID, Enrolment]
    courses: dict[uuid.UUID, Course]
    live: dict[uuid.UUID, CourseVersion]
    versions: dict[uuid.UUID, CourseVersion]
    done: dict[uuid.UUID, dict[uuid.UUID, StepProgress]]
    ever_done: set[uuid.UUID]
    steps: dict[uuid.UUID, list[CourseStep]] = field(default_factory=dict)

    def version(self, course_id: uuid.UUID) -> CourseVersion | None:
        e = self.enrolments.get(course_id)
        if e and e.version_id:
            return self.versions.get(e.version_id)
        return self.live.get(course_id)


def _mine(db: TenantSession, who: Principal) -> Mine:
    rows = {e.course_id: e for e in repo.enrolments(db, user_id=who.user_id)}
    groups = repo.groups_of(db, who.user_id)
    cohorts = repo.course_groups(db)
    live = {v.course_id: v for v in repo.versions(db, None, "published")}
    found = {
        c.id: c
        for c in repo.every(db, Course, 10_000)
        if c.id in rows
        or (
            c.archived_at is None
            and c.id in live
            and (
                c.visibility == "catalogue"
                or (c.visibility == "cohort" and groups & cohorts.get(c.id, set()))
            )
        )
    }
    versions = {v.id: v for v in repo.versions(db, found)}
    done = repo.progress(db, [e.id for e in rows.values()])
    me = Mine(who, rows, found, live, versions, done, repo.courses_finished(db, who.user_id))
    shown = [v.id for c in found if (v := me.version(c))]
    for x in repo.steps(db, shown):
        me.steps.setdefault(x.version_id, []).append(x)
    return me


def _card(me: Mine, course: Course, waits: set[uuid.UUID]) -> dict[str, object] | None:
    version, e = me.version(course.id), me.enrolments.get(course.id)
    if version is None:
        return None
    required = {x.key for x in me.steps.get(version.id, []) if x.required}
    done = progress.done_keys(me.done.get(e.id, {})) if e else set()
    status = "available"
    if e:
        status = "done" if e.completed_at else "started" if e.started_at else "enrolled"
    return {
        "id": course.id,
        "code": course.code,
        "title": version.title,
        "description": version.description,
        "language": version.language,
        "track": course.track,
        "status": status,
        "due_on": e.due_on if e else None,
        "completed_at": e.completed_at if e else None,
        "steps": len(required),
        "steps_done": len(required & done),
        "waits_for": [
            {"id": c, "title": me.live[c].title, "language": me.live[c].language}
            if c in me.live
            else {"id": c, "title": "", "language": "en"}
            for c in sorted(waits)
            if not (e and e.started_at)
        ],
    }


def home(db: TenantSession, who: Principal) -> s.LearnerHome:
    me = _mine(db, who)
    waits = graph.waits_for(db, who.user_id, list(me.courses), me.ever_done)
    cards = {c.id: _card(me, c, waits[c.id]) for c in me.courses.values()}
    shown = {k: s.LearnerCourse.model_validate(v) for k, v in cards.items() if v}
    mine = [c for k, c in shown.items() if k in me.enrolments]
    rest = [c for k, c in shown.items() if k not in me.enrolments]
    # What is due first comes first, and finished courses go last.
    mine.sort(
        key=lambda c: (c.status == "done", c.due_on is None, str(c.due_on), c.title.casefold())
    )
    return s.LearnerHome(mine=mine, catalogue=sorted(rest, key=lambda c: c.title.casefold()))


def course(
    db: TenantSession, who: Principal, course_id: uuid.UUID, language: str
) -> s.LearnerCourseOut:
    _catch_up(db, who, course_id)
    me = _mine(db, who)
    found = me.courses.get(course_id)
    version = me.version(course_id)
    if found is None or version is None:
        raise NotFound("Course not found")
    waits = graph.waits_for(db, who.user_id, [course_id], me.ever_done)[course_id]
    card = _card(me, found, waits)
    e = me.enrolments.get(course_id)
    steps = me.steps.get(version.id, [])
    own = me.done.get(e.id, {}) if e else {}
    locked = progress.locked_steps(version, steps, progress.done_keys(own))
    tried = {a.step_key for a in repo.attempts(db, e.id)} if e else set()
    links = repo.step_guides(db, [x.id for x in steps])
    guides = {g.guide_id: g for g in delivery.library(db, who, language)} if links else {}

    def status(x: CourseStep) -> str:
        if (p := own.get(x.key)) and p.completed_at:
            return "done"
        if e is None or not e.started_at or x.key in locked:
            return "locked"
        return "started" if x.key in tried else "open"

    content = [
        {
            "id": x.id,
            "title": x.title,
            "kind": x.kind,
            "required": x.required,
            "minutes": x.minutes,
            "status": status(x),
            "best_score": own[x.key].best_score if x.key in own else None,
            # A guide that is no longer in effect, or not for this reader, is simply not listed.
            "guides": [
                {
                    "key": guides[g].key,
                    "title": guides[g].title,
                    "language": guides[g].title_language,
                }
                for g in links.get(x.id, [])
                if g in guides
            ],
        }
        for x in steps
    ]
    newest = me.live.get(course_id)
    return s.LearnerCourseOut.model_validate(
        {
            **(card or {}),
            "ordered": version.ordered,
            "nudged_at": team.last_nudge(db, e.id) if e and not e.completed_at else None,
            "newer_version": bool(newest and newest.id != version.id),
            "content": content,
        }
    )


def _catch_up(db: TenantSession, who: Principal, course_id: uuid.UUID) -> None:
    """Count what a package reported since the worker last looked."""
    e = repo.enrolment(db, who.user_id, course_id, lock=True)
    if e and e.removed_at is None and e.started_at:
        progress.count(db, e)
        training.settle(db, e)


def join(db: TenantSession, who: Principal, course_id: uuid.UUID) -> None:
    me = _mine(db, who)
    if course_id not in me.courses:
        raise NotFound("Course not found")
    if course_id not in me.enrolments:
        enrolment.enrol(db, who.user_id, course_id, source="self", actor_ref=who.actor_ref)


def start(db: TenantSession, who: Principal, course_id: uuid.UUID) -> None:
    """Fixes the version. From now on this person keeps it, even when a newer one appears."""
    e = repo.enrolment(db, who.user_id, course_id, lock=True)
    if e is None or e.removed_at:
        raise NotFound("Course not found")
    if e.started_at:
        return
    me = _mine(db, who)
    version = me.live.get(course_id)
    if version is None or me.courses[course_id].archived_at:
        raise Conflict("This course is no longer offered", code="course_closed")
    if graph.waits_for(db, who.user_id, [course_id], me.ever_done)[course_id]:
        raise Conflict("Finish the courses before this one first", code="prerequisites")
    e.version_id, e.started_at = version.id, utcnow()
    audit.record(
        db, "enrolment.started", entity_type="enrolment", entity_id=str(e.id),
        actor_ref=who.actor_ref, course_id=str(course_id), number=version.number,
    )  # fmt: skip
    db.flush()
    training.settle(db, e)


# ---------------------------------------------------------------------------- one step


@dataclass(frozen=True)
class Here:
    enrolment: Enrolment
    version: CourseVersion
    step: CourseStep
    done: bool


def open_step(
    db: TenantSession, who: Principal, course_id: uuid.UUID, step_id: uuid.UUID, *kinds: str
) -> Here:
    """The step, if this person may open it now. The enrolment stays locked until the end."""
    e = repo.enrolment(db, who.user_id, course_id, lock=True)
    if e is None or e.removed_at:
        raise NotFound("Course not found")
    if e.version_id is None:
        raise Conflict("Start the course first", code="not_started")
    progress.count(db, e)
    steps = repo.steps(db, [e.version_id])
    step = next((x for x in steps if x.id == step_id), None)
    version = repo.one(db, CourseVersion, e.version_id)
    if step is None or version is None or (kinds and step.kind not in kinds):
        raise NotFound("Step not found")
    done = progress.done_keys(repo.progress(db, [e.id]).get(e.id, {}))
    if step.key in progress.locked_steps(version, steps, done):
        raise Forbidden("Finish the steps before this one first", code="step_locked")
    return Here(e, version, step, step.key in done)


def _open_attempt(db: TenantSession, here: Here, *, fresh: bool = False) -> StepAttempt:
    """Go on with the last attempt. A new one starts only when that is finished and asked for."""
    now = utcnow()
    last = next(reversed(repo.attempts(db, here.enrolment.id, here.step.key)), None)
    if last is None or last.step_id != here.step.id:
        return progress.new_attempt(db, here.enrolment, here.step, now)
    if fresh and (last.completed or last.passed is False):
        return progress.new_attempt(db, here.enrolment, here.step, now)
    return last


def content(
    db: TenantSession, who: Principal, course_id: uuid.UUID, step_id: uuid.UUID
) -> s.StepContent:
    here = open_step(db, who, course_id, step_id)
    step, body = here.step, here.step.body
    out = s.StepContent(id=step.id, title=step.title, kind=step.kind, done=here.done)
    if step.kind == "lesson":
        out.lesson = [_part(db, b) for b in body["blocks"]]
    elif step.kind == "quiz":
        out.quiz = _quiz(here, repo.attempts(db, here.enrolment.id, step.key))
    elif step.kind == "link":
        out.link = s.LinkBody(kind="link", **body)
    elif step.kind == "session":
        out.note = body["note"]
        out.sessions = training.cards(db, who, (course_id, step.key))
    elif step.kind == "assignment":
        out.instructions = body["instructions"]
        out.rubric = rubric(step, {})
        attempts = repo.attempts(db, here.enrolment.id, step.key)
        sent = repo.submissions_for(db, [a.id for a in attempts])
        if sent:
            out.work = _work(db, step, sent[0])
    elif step.kind == "package" and step.courseware_id:
        ware = repo.one(db, Courseware, step.courseware_id)
        attempts = repo.attempts(db, here.enrolment.id, step.key)
        states = (
            {x.item_id: x for x in repo.package_states(db, attempts[-1].id)} if attempts else {}
        )
        out.package = [
            s.PackageItem(
                title=i["title"], completed=i["id"] in states and states[i["id"]].completed
            )
            for i in (ware.items if ware else [])
        ]
    return out


def _part(db: TenantSession, block: dict[str, object]) -> s.LessonPart:
    image = None
    if block.get("upload_id"):
        upload = ops.upload(db, uuid.UUID(str(block["upload_id"])))
        if upload and upload.object_key and upload.media_type:
            image = private_storage().presign_view(upload.object_key, upload.media_type)
    return s.LessonPart.model_validate({**block, "image": image})


def readable_lessons(
    db: TenantSession, who: Principal
) -> list[tuple[CourseVersion, CourseStep, bool]]:
    """Lessons of started courses that are open, or open after reading the lessons before them."""
    me, out = _mine(db, who), []
    for course_id, e in me.enrolments.items():
        version = me.version(course_id)
        if e.removed_at or not e.started_at or course_id not in me.courses or version is None:
            continue
        steps = me.steps.get(version.id, [])
        done = progress.done_keys(me.done.get(e.id, {}))
        reached = set(done)
        while True:
            locked = progress.locked_steps(version, steps, reached)
            more = {x.key for x in steps if x.kind == "lesson" and x.key not in locked}
            if more <= reached:
                break
            reached |= more
        out += [
            (version, x, x.key in done) for x in steps if x.kind == "lesson" and x.key in reached
        ]
    return out


def words_only(step: CourseStep) -> list[s.LessonPart]:
    """A picture keeps its description. Its address would stop working within minutes."""
    return [s.LessonPart.model_validate({**b, "image": None}) for b in step.body["blocks"]]


def confirm(
    db: TenantSession,
    who: Principal,
    course_id: uuid.UUID,
    step_id: uuid.UUID,
    *,
    lesson_only: bool = False,
) -> None:
    """The learner says that they have read a lesson or opened a link."""
    here = open_step(
        db, who, course_id, step_id, *(("lesson",) if lesson_only else ("lesson", "link"))
    )
    if not here.done:
        progress.finish(db, here.enrolment, _open_attempt(db, here), passed=None)


# ---------------------------------------------------------------------------- quizzes


def _quiz(here: Here, attempts: Sequence[StepAttempt]) -> s.QuizState:
    body = here.step.body
    used = [a for a in attempts if a.completed]
    open_ = next((a for a in attempts if not a.completed and a.step_id == here.step.id), None)
    frozen = {q["id"]: q for q in here.step.frozen}
    return s.QuizState(
        attempts_used=len(used),
        attempts_allowed=body["attempts"],
        pass_percent=body["pass_percent"],
        questions=min(body["draw"] or len(frozen), len(frozen)),
        attempt_id=open_.id if open_ else None,
        asked=[questions.ask(frozen[d["id"]], d["order"]) for d in open_.state["drawn"]]
        if open_
        else [],
    )


def start_quiz(
    db: TenantSession, who: Principal, course_id: uuid.UUID, step_id: uuid.UUID
) -> s.QuizState:
    here = open_step(db, who, course_id, step_id, "quiz")
    attempts = repo.attempts(db, here.enrolment.id, here.step.key)
    state = _quiz(here, attempts)
    if state.attempt_id is None:
        if state.attempts_allowed and state.attempts_used >= state.attempts_allowed:
            raise Conflict("You have no attempts left", code="no_attempts_left")
        body = here.step.body
        attempt = progress.new_attempt(db, here.enrolment, here.step, utcnow())
        attempt.state = {
            "drawn": questions.draw(here.step.frozen, body["draw"], shuffle=body["shuffle"])
        }
        db.flush()
        state = _quiz(here, [*attempts, attempt])
    return state


def submit_quiz(
    db: TenantSession,
    who: Principal,
    course_id: uuid.UUID,
    step_id: uuid.UUID,
    given: Sequence[s.AnswerIn],
) -> s.QuizDone:
    here = open_step(db, who, course_id, step_id, "quiz")
    attempts = repo.attempts(db, here.enrolment.id, here.step.key)
    attempt = next((a for a in attempts if not a.completed and a.step_id == here.step.id), None)
    if attempt is None:
        raise Conflict("Start the quiz first", code="no_open_attempt")
    frozen = {q["id"]: q for q in here.step.frozen}
    drawn = [frozen[d["id"]] for d in attempt.state["drawn"]]
    answers = {a.question_id: a for a in given}
    right = {q["id"]: questions.is_right(q, answers.get(q["id"])) for q in drawn}
    score = sum(q["points"] for q in drawn if right[q["id"]]) / sum(q["points"] for q in drawn)
    body = here.step.body
    # Compared as whole percent, the way it is shown, so 69.6 % never reads as a failed 70 %.
    # A quiz before the training only measures where somebody starts.
    passed = body.get("measures") == "before" or round(score * 100) >= body["pass_percent"]
    now = utcnow()
    attempt.state = {
        **attempt.state,
        "answers": {
            k: a.model_dump(exclude={"question_id"}) for k, a in answers.items() if k in right
        },
        "right": right,
    }
    attempt.seconds = min(int((now - attempt.started_at).total_seconds()), 4 * 3600)
    progress.finish(db, here.enrolment, attempt, passed=passed, score=score)
    allowed = body["attempts"]
    left = max(0, allowed - sum(a.completed for a in attempts)) if allowed else None
    show = body["answers"] == "always" or (body["answers"] == "when_done" and (passed or left == 0))
    return s.QuizDone(
        passed=passed,
        score=score,
        attempts_left=left,
        results=[questions.explain(q, right[q["id"]]) for q in drawn] if show else [],
    )


# ---------------------------------------------------------------------------- packages and video


def launch(
    db: TenantSession,
    who: Principal,
    course_id: uuid.UUID,
    step_id: uuid.UUID,
    *,
    fresh: bool,
) -> s.LaunchOut:
    here = open_step(db, who, course_id, step_id, "package")
    attempt = _open_attempt(db, here, fresh=fresh)
    assert here.step.courseware_id
    return courseware.launch(
        db, who, here.step.courseware_id, attempt_id=attempt.id, language=here.version.language,
        expected_seconds=here.step.minutes * 60,
    )  # fmt: skip


def play(db: TenantSession, who: Principal, course_id: uuid.UUID, step_id: uuid.UUID) -> s.PlayOut:
    here = open_step(db, who, course_id, step_id, "video")
    attempt = _open_attempt(db, here)
    assert here.step.video_id
    return videos.play(db, who, videos.get(db, here.step.video_id), attempt=attempt, step=here.step)


def keep_open(db: TenantSession, who: Principal, launch_id: uuid.UUID) -> bool:
    """Keep the package open. True when its step is done."""
    return _count(db, courseware.keep(db, who, launch_id))


def close(db: TenantSession, who: Principal, launch_id: uuid.UUID) -> bool:
    return _count(db, courseware.close(db, who, launch_id))


def _count(db: TenantSession, row: LaunchSession) -> bool:
    attempt = repo.one(db, StepAttempt, row.attempt_id) if row.attempt_id else None
    if attempt is None:
        return False  # a preview
    e = repo.one(db, Enrolment, attempt.enrolment_id, lock=True)
    if e is None:
        return False
    progress.count(db, e)
    return attempt.step_key in progress.done_keys(repo.progress(db, [e.id]).get(e.id, {}))


# ---------------------------------------------------------------------------- assignments


def rubric(step: CourseStep, marks: dict[str, int]) -> list[s.CriterionOut]:
    return [
        s.CriterionOut(title=c["title"], points=c["points"], given=marks.get(str(i)))
        for i, c in enumerate(step.body["rubric"])
    ]


def _work(db: TenantSession, step: CourseStep, row: Submission) -> s.WorkOut:
    upload = ops.upload(db, row.upload_id) if row.upload_id else None
    return s.WorkOut(
        state=row.state,
        submitted_at=row.submitted_at,
        text=row.text,
        filename=upload.filename if upload else None,
        feedback=row.feedback,
        rubric=rubric(step, row.marks),
    )


def submit_work(
    db: TenantSession, who: Principal, course_id: uuid.UUID, step_id: uuid.UUID, body: s.WorkIn
) -> None:
    here = open_step(db, who, course_id, step_id, "assignment")
    attempts = repo.attempts(db, here.enrolment.id, here.step.key)
    sent = repo.submissions_for(db, [a.id for a in attempts])
    if here.done or any(x.state == "submitted" for x in sent):
        raise Conflict("Your work is already handed in", code="already_submitted")
    if body.upload_id:
        upload = ops.upload(db, body.upload_id)
        if (
            upload is None
            or upload.created_by_ref != who.actor_ref
            or upload.kind != "work"
            or upload.status != "ready"
        ):
            raise Conflict("The upload is not ready", code="upload_not_ready")
    now = utcnow()
    attempt = progress.new_attempt(db, here.enrolment, here.step, now)
    db.add(
        Submission(
            id=uuid.uuid4(), tenant_id=db.tenant_id, attempt_id=attempt.id, user_id=who.user_id,
            user_ref=who.actor_ref, text=body.text.strip(), upload_id=body.upload_id,
            submitted_at=now,
        )
    )  # fmt: skip
    db.flush()


# ---------------------------------------------------------------------------- from a guide


def teaching(db: TenantSession, who: Principal, key: str) -> list[s.CourseRef]:
    """Courses about a guide, for somebody who is reading it."""
    guide = next((g for g in delivery.library(db, who, "en") if g.key == key), None)
    if guide is None:
        return []
    me = _mine(db, who)
    return [
        s.CourseRef(id=c.id, title=v.title, language=v.language)
        for c, v in repo.courses_linking(db, guide.guide_id)
        if c.id in me.courses
    ]
