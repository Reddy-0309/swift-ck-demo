"""What learners do. No model is reachable from here (invariant 10)."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Path, Query, Response

from app.api.deps import DB, CurrentUser, HomeDB, needs
from app.core.capabilities import Cap
from app.schemas import learn as s
from app.services.learn import learner, videos

router = APIRouter(prefix="/api", tags=["learn"])
#: People learn in their own organisation, never in one that they are visiting.
LEARN = needs(Cap.COURSE_LEARN, home_only=True)
#: Also used by staff who preview a package or a video.
OPENED = needs(Cap.COURSE_LEARN)
Language = Annotated[str, Query(min_length=2, max_length=8)]
STEP = "/learn/courses/{course_id}/steps/{step_id}"
PLAYLIST = "application/vnd.apple.mpegurl"


@router.get("/learn", dependencies=LEARN)
def home(who: CurrentUser, db: HomeDB) -> s.LearnerHome:
    return learner.home(db, who)


@router.get("/learn/courses/{course_id}", dependencies=LEARN)
def course(
    course_id: uuid.UUID, who: CurrentUser, db: HomeDB, language: Language = "en"
) -> s.LearnerCourseOut:
    return learner.course(db, who, course_id, language)


@router.post("/learn/courses/{course_id}/join", status_code=204, dependencies=LEARN)
def join(course_id: uuid.UUID, who: CurrentUser, db: HomeDB) -> None:
    learner.join(db, who, course_id)


@router.post("/learn/courses/{course_id}/start", status_code=204, dependencies=LEARN)
def start(course_id: uuid.UUID, who: CurrentUser, db: HomeDB) -> None:
    learner.start(db, who, course_id)


@router.get("/learn/guides/{key}/courses", dependencies=LEARN)
def courses_about(
    key: Annotated[str, Path(max_length=120)], who: CurrentUser, db: HomeDB
) -> list[s.CourseRef]:
    """Courses that use this guide and are open to the reader."""
    return learner.teaching(db, who, key)


@router.get(STEP, dependencies=LEARN)
def step(course_id: uuid.UUID, step_id: uuid.UUID, who: CurrentUser, db: HomeDB) -> s.StepContent:
    return learner.content(db, who, course_id, step_id)


@router.post(STEP + "/done", status_code=204, dependencies=LEARN)
def confirm(course_id: uuid.UUID, step_id: uuid.UUID, who: CurrentUser, db: HomeDB) -> None:
    learner.confirm(db, who, course_id, step_id)


@router.post(STEP + "/quiz", dependencies=LEARN)
def start_quiz(
    course_id: uuid.UUID, step_id: uuid.UUID, who: CurrentUser, db: HomeDB
) -> s.QuizState:
    return learner.start_quiz(db, who, course_id, step_id)


@router.post(STEP + "/quiz/answers", dependencies=LEARN)
def submit_quiz(
    course_id: uuid.UUID, step_id: uuid.UUID, body: s.QuizAnswers, who: CurrentUser, db: HomeDB
) -> s.QuizDone:
    return learner.submit_quiz(db, who, course_id, step_id, body.answers)


@router.post(STEP + "/work", status_code=204, dependencies=LEARN)
def submit_work(
    course_id: uuid.UUID, step_id: uuid.UUID, body: s.WorkIn, who: CurrentUser, db: HomeDB
) -> None:
    learner.submit_work(db, who, course_id, step_id, body)


@router.post(STEP + "/launch", status_code=201, dependencies=LEARN)
def launch(
    course_id: uuid.UUID, step_id: uuid.UUID, body: s.LaunchNew, who: CurrentUser, db: HomeDB
) -> s.LaunchOut:
    return learner.launch(db, who, course_id, step_id, fresh=body.fresh)


@router.post(STEP + "/play", status_code=201, dependencies=LEARN)
def play(course_id: uuid.UUID, step_id: uuid.UUID, who: CurrentUser, db: HomeDB) -> s.PlayOut:
    return learner.play(db, who, course_id, step_id)


# ---------------------------------------------------------------------------- an open package


@router.post("/launches/{launch_id}/beat", dependencies=OPENED)
def keep_open(launch_id: uuid.UUID, who: CurrentUser, db: DB) -> s.LaunchBeat:
    return s.LaunchBeat(done=learner.keep_open(db, who, launch_id))


@router.post("/launches/{launch_id}/close", dependencies=OPENED)
def close(launch_id: uuid.UUID, who: CurrentUser, db: DB) -> s.LaunchBeat:
    return s.LaunchBeat(done=learner.close(db, who, launch_id))


# ---------------------------------------------------------------------------- an open video


@router.get("/play/{play_id}/index.m3u8", dependencies=OPENED)
def video_index(play_id: uuid.UUID, who: CurrentUser, db: DB) -> Response:
    return Response(videos.index(db, who, play_id), media_type=PLAYLIST)


@router.get("/play/{play_id}/{key}.m3u8", dependencies=OPENED)
def video_playlist(
    play_id: uuid.UUID, key: Annotated[str, Path(max_length=20)], who: CurrentUser, db: DB
) -> Response:
    """The segments' addresses work for five minutes."""
    return Response(videos.playlist(db, who, play_id, key), media_type=PLAYLIST)


@router.post("/play/{play_id}/beat", dependencies=OPENED)
def video_beat(play_id: uuid.UUID, body: s.Beat, who: CurrentUser, db: DB) -> s.BeatOut:
    return videos.beat(db, who, play_id, body)


@router.post("/play/{play_id}/answer", dependencies=OPENED)
def video_answer(play_id: uuid.UUID, body: s.AnswerIn, who: CurrentUser, db: DB) -> s.Answered:
    return videos.answer(db, who, play_id, body)
