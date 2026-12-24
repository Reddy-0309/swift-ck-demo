"""Course surveys. Answers carry no name, and join the figures several at a time."""

from __future__ import annotations

import secrets
import uuid
from collections.abc import Mapping, Sequence
from typing import Any

from app.core import audit
from app.core.config import get_settings
from app.core.db import TenantSession
from app.core.errors import Conflict, Invalid, NotFound
from app.core.principal import Principal
from app.models import Survey, SurveyAnswer, SurveyReceipt
from app.repositories import impact as store
from app.repositories import learn as repo
from app.schemas import impact as s
from app.services.impact import periods
from app.services.learn import courses


def keyed(old: Sequence[Mapping[str, Any]], new: Sequence[s.SurveyQuestion | s.ChecklistItem]
) -> list[dict[str, Any]]:  # fmt: skip
    """Keep a key only while the words stay the same, so results never move to another meaning."""
    before = {o["key"]: {k: v for k, v in o.items() if k != "key"} for o in old}
    out, used = [], set()
    for n in new:
        content = n.model_dump(exclude={"key"})
        key = n.key if n.key and n.key not in used and before.get(n.key) == content else None
        key = key or secrets.token_hex(4)
        used.add(key)
        out.append({"key": key, **content})
    return out


def _out(row: Survey) -> s.SurveyOut:
    return s.SurveyOut(
        open=row.open, questions=[s.SurveyAsked(**q) for q in row.questions],
        row_version=row.row_version,
    )  # fmt: skip


def shown(db: TenantSession, course_id: uuid.UUID) -> s.SurveyOut | None:
    courses.get(db, course_id)
    row = store.survey(db, course_id)
    return _out(row) if row else None


def save(
    db: TenantSession, actor: Principal, course_id: uuid.UUID, body: s.SurveyIn
) -> s.SurveyOut:
    courses.get(db, course_id, lock=True)
    row = store.survey(db, course_id, lock=True)
    if (row.row_version if row else None) != body.row_version:
        raise Conflict("Someone else changed this. Reload and try again.", code="stale")
    if row is None:
        row = Survey(
            id=uuid.uuid4(), tenant_id=db.tenant_id, course_id=course_id, open=body.open,
            questions=keyed([], body.questions),
        )  # fmt: skip
        db.add(row)
    else:
        row.open, row.questions = body.open, keyed(row.questions, body.questions)
    db.flush()
    audit.record(
        db, "survey.changed", entity_type="course", entity_id=str(course_id),
        actor_ref=actor.actor_ref, questions=len(row.questions), open=row.open,
    )  # fmt: skip
    return _out(row)


def mine(db: TenantSession, who: Principal, course_id: uuid.UUID) -> s.SurveyForMe:
    round_ = repo.enrolment(db, who.user_id, course_id)
    if round_ is None or round_.removed_at:
        raise NotFound("Course not found")
    row = store.survey(db, course_id)
    if row is None or not row.open:
        return s.SurveyForMe(state="none", questions=[])
    if store.answered(db, row.id, who.user_id):
        return s.SurveyForMe(state="answered", questions=[])
    if course_id not in repo.courses_finished(db, who.user_id):
        return s.SurveyForMe(state="later", questions=[])
    return s.SurveyForMe(state="open", questions=[s.SurveyAsked(**q) for q in row.questions])


def answer(db: TenantSession, who: Principal, course_id: uuid.UUID, body: s.SurveyReply) -> None:
    # The lock keeps one person from answering twice, and answers from being released early.
    row = store.survey(db, course_id, lock=True)
    state = mine(db, who, course_id).state
    if row is None or state != "open":
        raise Conflict("You cannot answer this survey now", code=f"survey_{state}")
    kinds = {q["key"]: q["kind"] for q in row.questions}
    if any(kinds.get(k) != "rating" for k in body.ratings) or any(
        kinds.get(k) != "text" for k in body.texts
    ):
        raise Invalid("The survey changed. Reload it and answer again.", code="survey_changed")
    answers: dict[str, Any] = {**body.ratings, **{k: v for k, v in body.texts.items() if v}}
    if not answers:
        raise Invalid("Answer at least one question", code="nothing_answered")
    db.add(SurveyReceipt(tenant_id=db.tenant_id, survey_id=row.id, user_id=who.user_id))
    db.add(SurveyAnswer(id=uuid.uuid4(), tenant_id=db.tenant_id, survey_id=row.id, answers=answers))
    db.flush()
    store.release(db, row.id, get_settings().min_cell_size, periods.today(db)[0])
