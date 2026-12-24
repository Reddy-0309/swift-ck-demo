"""Sessions that people attend, in a room or online."""

from __future__ import annotations

import uuid

from fastapi import APIRouter

from app.api.deps import DB, CurrentUser, HomeDB, needs
from app.api.routes.learn import LEARN, STEP
from app.core.capabilities import Cap
from app.schemas import training as t
from app.schemas.learn import Made, SessionCard
from app.services.learn import attending, training

router = APIRouter(prefix="/api", tags=["sessions"])
MANAGE = needs(Cap.SESSION_MANAGE)
#: Instructors reach only the sessions they run. The service checks that.
RUN = needs(Cap.SESSION_RUN, Cap.SESSION_MANAGE)
RECORD = needs(Cap.ATTENDANCE_RECORD, Cap.SESSION_MANAGE)
BOOKING = STEP + "/sessions/{session_id}"


@router.get("/sessions", dependencies=RUN)
def sessions(who: CurrentUser, db: DB, past: bool = False) -> list[t.SessionListed]:
    return training.listing(db, who, past=past)


@router.get("/session-choices", dependencies=MANAGE)
def choices(db: DB) -> t.SessionChoices:
    return training.choices(db)


@router.post("/sessions", status_code=201, dependencies=MANAGE)
def plan(body: t.SessionNew, who: CurrentUser, db: DB) -> Made:
    return Made(id=training.plan(db, who, body))


@router.get("/sessions/{session_id}", dependencies=RUN)
def session(session_id: uuid.UUID, who: CurrentUser, db: DB) -> t.SessionDetail:
    return training.detail(db, who, session_id)


@router.put("/sessions/{session_id}", status_code=204, dependencies=MANAGE)
def change(session_id: uuid.UUID, body: t.SessionChange, who: CurrentUser, db: DB) -> None:
    training.change(db, who, session_id, body)


@router.post("/sessions/{session_id}/cancel", status_code=204, dependencies=MANAGE)
def cancel(session_id: uuid.UUID, who: CurrentUser, db: DB) -> None:
    training.cancel(db, who, session_id)


@router.post("/sessions/{session_id}/people", dependencies=MANAGE)
def add_people(
    session_id: uuid.UUID, body: t.SessionPeople, who: CurrentUser, db: DB
) -> t.SeatsOut:
    return training.add_people(db, who, session_id, body.user_ids)


@router.delete("/sessions/{session_id}/people/{user_id}", status_code=204, dependencies=MANAGE)
def remove_person(session_id: uuid.UUID, user_id: uuid.UUID, who: CurrentUser, db: DB) -> None:
    training.remove_person(db, who, session_id, user_id)


@router.put(
    "/sessions/{session_id}/people/{user_id}/attendance", status_code=204, dependencies=RECORD
)
def mark(session_id: uuid.UUID, user_id: uuid.UUID, body: t.Mark, who: CurrentUser, db: DB) -> None:
    training.mark(db, who, session_id, user_id, body.attended)


@router.get("/sessions/{session_id}/code", dependencies=RUN)
def code(session_id: uuid.UUID, who: CurrentUser, db: DB) -> t.CheckInCode:
    """What the screen in the room shows. It changes every 20 seconds."""
    return training.current_code(db, who, session_id)


# ---------------------------------------------------------------------------- learners


@router.get("/learn/sessions", dependencies=LEARN)
def mine(who: CurrentUser, db: HomeDB) -> list[SessionCard]:
    """The learner's own seats and waiting places still to come."""
    return training.cards(db, who)


@router.post(BOOKING, dependencies=LEARN)
def book(
    course_id: uuid.UUID, step_id: uuid.UUID, session_id: uuid.UUID, who: CurrentUser, db: HomeDB
) -> t.SeatOut:
    return t.SeatOut(state=attending.book(db, who, course_id, step_id, session_id))


@router.delete(BOOKING, status_code=204, dependencies=LEARN)
def leave(
    course_id: uuid.UUID, step_id: uuid.UUID, session_id: uuid.UUID, who: CurrentUser, db: HomeDB
) -> None:
    attending.leave(db, who, course_id, step_id, session_id)


@router.post("/learn/check-in", status_code=204, dependencies=LEARN)
def check_in(body: t.CheckIn, who: CurrentUser, db: HomeDB) -> None:
    attending.check_in(db, who, body.session_id, body.code)


@router.post("/learn/sessions/{session_id}/rating", status_code=204, dependencies=LEARN)
def rate(session_id: uuid.UUID, body: t.Rating, who: CurrentUser, db: HomeDB) -> None:
    training.rate(db, who, session_id, body)
