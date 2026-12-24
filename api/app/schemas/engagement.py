from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import Field, StringConstraints

from app.schemas.identity import In, Out
from app.schemas.knowledge import Language, RowVersion
from app.schemas.learn import AnswerIn, Asked, QuestionIn, Title


class Extras(In):
    rewards: bool = False
    leaderboard: bool = False
    feed: bool = False
    questions: bool = False
    row_version: int = Field(default=0, ge=0)


class ExtrasOut(Out):
    rewards: bool
    leaderboard: bool
    feed: bool
    questions: bool
    row_version: int


Badge = Literal["course_1", "course_5", "course_10", "days_7", "days_30", "points_500"]


class Rank(Out):
    name: str
    points: int
    place: int
    me: bool


class Team(Out):
    name: str
    #: Empty while too few people take part to keep anybody from standing out.
    ranks: list[Rank]
    enough: bool


class MyExtras(Out):
    """What is on for this person. Everything is off until the organisation turns it on."""

    rewards: bool
    leaderboard: bool
    feed: bool
    questions: bool
    points: int
    days_in_a_row: int
    badges: list[Badge]
    on_leaderboard: bool
    teams: list[Team]


class Join(In):
    on: bool


CardText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=600)]


class CardIn(In):
    title: Title
    text: CardText
    language: Language
    guide_id: uuid.UUID | None = None
    question: QuestionIn | None = None
    row_version: int = Field(default=0, ge=0)


class CardOut(Out):
    id: uuid.UUID
    title: str
    text: str
    language: str
    guide_id: uuid.UUID | None
    question: QuestionIn | None
    state: str
    seen: int
    right: int
    row_version: int


class CardMove(In):
    state: Literal["published", "archived"]
    row_version: RowVersion


class CardShown(Out):
    id: uuid.UUID
    title: str
    text: str
    language: str
    guide_key: str | None
    question: Asked | None


class CardSeen(In):
    answer: AnswerIn | None = None


class CardResult(Out):
    right: bool | None
    answer: str | None
    explanation: str | None


class Ask(In):
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=5, max_length=1000)]


class AskedOut(Out):
    """No name: the people on the course see the question and the answer only."""

    id: uuid.UUID
    text: str
    answer: str
    state: Literal["waiting", "shown", "hidden"]
    mine: bool


class ToAnswer(Out):
    id: uuid.UUID
    course: str
    text: str
    learner: str
    asked_at: datetime
    answer: str
    state: str


class Moderate(In):
    state: Literal["shown", "hidden"]
    answer: Annotated[str, StringConstraints(strip_whitespace=True, max_length=4000)] = ""
