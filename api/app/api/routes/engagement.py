"""Optional extras: points, a team leaderboard, short cards and questions about a course."""

from __future__ import annotations

import uuid
from typing import Literal

from fastapi import APIRouter

from app.api.deps import DB, CurrentUser, HomeDB, needs
from app.api.routes.learn import LEARN, Language
from app.core.capabilities import Cap
from app.schemas import engagement as e
from app.schemas.learn import Made
from app.services.learn import engagement

router = APIRouter(prefix="/api", tags=["engagement"])
MANAGE = needs(Cap.COURSE_MANAGE)
ANSWER = needs(Cap.COURSE_MANAGE, Cap.ASSIGNMENT_GRADE)


@router.get("/engagement", dependencies=MANAGE)
def extras(db: DB) -> e.ExtrasOut:
    return engagement.extras(db)


@router.put("/engagement", status_code=204, dependencies=MANAGE)
def set_extras(body: e.Extras, who: CurrentUser, db: DB) -> None:
    engagement.set_extras(db, who, body)


@router.get("/feed-cards", dependencies=MANAGE)
def cards(db: DB) -> list[e.CardOut]:
    return engagement.cards(db)


@router.post("/feed-cards", status_code=201, dependencies=MANAGE)
def new_card(body: e.CardIn, who: CurrentUser, db: DB) -> Made:
    return Made(id=engagement.save_card(db, who, None, body))


@router.put("/feed-cards/{card_id}", dependencies=MANAGE)
def change_card(card_id: uuid.UUID, body: e.CardIn, who: CurrentUser, db: DB) -> Made:
    return Made(id=engagement.save_card(db, who, card_id, body))


@router.post("/feed-cards/{card_id}/state", status_code=204, dependencies=MANAGE)
def move_card(card_id: uuid.UUID, body: e.CardMove, who: CurrentUser, db: DB) -> None:
    engagement.move_card(db, who, card_id, body)


@router.get("/course-questions", dependencies=ANSWER)
def to_answer(
    who: CurrentUser, db: DB, state: Literal["waiting", "shown", "hidden"] = "waiting"
) -> list[e.ToAnswer]:
    return engagement.to_answer(db, who, state)


@router.post("/course-questions/{question_id}", status_code=204, dependencies=ANSWER)
def moderate(question_id: uuid.UUID, body: e.Moderate, who: CurrentUser, db: DB) -> None:
    engagement.moderate(db, who, question_id, body)


# ---------------------------------------------------------------------------- learners


@router.get("/learn/extras", dependencies=LEARN)
def mine(who: CurrentUser, db: HomeDB) -> e.MyExtras:
    return engagement.mine(db, who)


@router.put("/learn/leaderboard", status_code=204, dependencies=LEARN)
def join(body: e.Join, who: CurrentUser, db: HomeDB) -> None:
    engagement.join(db, who, body.on)


@router.get("/learn/feed", dependencies=LEARN)
def feed(who: CurrentUser, db: HomeDB, language: Language = "en") -> list[e.CardShown]:
    return engagement.feed(db, who, language)


@router.post("/learn/feed/{card_id}", dependencies=LEARN)
def see_card(card_id: uuid.UUID, body: e.CardSeen, who: CurrentUser, db: HomeDB) -> e.CardResult:
    return engagement.see_card(db, who, card_id, body)


@router.get("/learn/courses/{course_id}/questions", dependencies=LEARN)
def asked(course_id: uuid.UUID, who: CurrentUser, db: HomeDB) -> list[e.AskedOut]:
    return engagement.asked(db, who, course_id)


@router.post("/learn/courses/{course_id}/questions", status_code=204, dependencies=LEARN)
def ask(course_id: uuid.UUID, body: e.Ask, who: CurrentUser, db: HomeDB) -> None:
    engagement.ask(db, who, course_id, body.text)
