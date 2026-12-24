"""Questions: a frozen copy for each published version, what learners see, and marking.

Only the server marks. ``ask`` is the one way a question leaves for a browser.
"""

from __future__ import annotations

import random
import secrets
import uuid
from collections.abc import Sequence
from typing import Any

from app.core import audit
from app.core.db import TenantSession
from app.core.errors import Conflict, Invalid, NotFound
from app.core.principal import Principal
from app.models import Question, QuestionBank
from app.repositories import learn as repo
from app.schemas.knowledge import fields
from app.schemas.learn import (
    AnswerIn,
    Asked,
    AskedChoice,
    BankIn,
    BankListed,
    BankOut,
    QuestionIn,
    QuizResult,
)
from app.services.knowledge.people import check_language

type Frozen = dict[str, Any]


def get_bank(db: TenantSession, bank_id: uuid.UUID, *, lock: bool = False) -> QuestionBank:
    row = repo.one(db, QuestionBank, bank_id, lock=lock)
    if row is None:
        raise NotFound("Question bank not found")
    return row


def listing(db: TenantSession) -> list[BankListed]:
    counts = repo.question_counts(db)
    return [
        BankListed(id=b.id, title=b.title, language=b.language, count=counts.get(b.id, 0))
        for b in repo.every(db, QuestionBank)
    ]


def shown(db: TenantSession, bank: QuestionBank) -> BankOut:
    return BankOut.model_validate(
        {**fields(BankOut, bank), "questions": list(repo.questions(db, bank.id))}
    )


def save_bank(
    db: TenantSession, actor: Principal, bank_id: uuid.UUID | None, body: BankIn
) -> QuestionBank:
    check_language(body.language)
    if bank_id is None:
        bank = QuestionBank(
            id=uuid.uuid4(), tenant_id=db.tenant_id, title=body.title, language=body.language,
            created_by_ref=actor.actor_ref,
        )  # fmt: skip
        db.add(bank)
        db.flush()
    else:
        bank = get_bank(db, bank_id, lock=True)
        if bank.row_version != body.row_version:
            raise Conflict("Someone else changed this. Reload and try again.", code="stale")
        bank.title, bank.language = body.title, body.language
        # A change to the questions alone must still count as a change to the bank.
        bank.row_version = body.row_version + 1
    rows = [
        Question(
            id=uuid.uuid4(),
            tenant_id=db.tenant_id,
            bank_id=bank.id,
            position=i,
            **q.model_dump(include=set(QuestionIn.model_fields)),
        )
        for i, q in enumerate(body.questions)
    ]
    repo.replace_questions(db, bank.id, rows)
    repo.note_bank_editor(db, bank.id, actor.actor_ref)
    audit.record(
        db, "bank.changed", entity_type="question_bank", entity_id=str(bank.id),
        actor_ref=actor.actor_ref, questions=len(rows),
    )  # fmt: skip
    return bank


def freeze(row: Question | QuestionIn) -> Frozen:
    """A copy with new ids. An id must not show the order in which the author typed."""
    choices = [c if isinstance(c, dict) else c.model_dump() for c in row.choices]
    return {
        "id": secrets.token_hex(6),
        "kind": row.kind,
        "prompt": row.prompt,
        "choices": [{**c, "id": secrets.token_hex(4)} for c in choices],
        "answer": row.answer,
        "tolerance": row.tolerance,
        "explanation": row.explanation,
        "points": row.points,
    }


def thaw(frozen: Frozen) -> QuestionIn:
    """The question as its author typed it."""
    kept = {k: v for k, v in frozen.items() if k != "id"}
    choices = [{k: v for k, v in c.items() if k != "id"} for c in frozen["choices"]]
    return QuestionIn.model_validate({**kept, "choices": choices})


def draw(frozen: Sequence[Frozen], count: int, *, shuffle: bool) -> list[Frozen]:
    """The questions of one attempt, as ids in the order they are shown."""
    rng = random.SystemRandom()
    chosen = list(frozen)
    if count and count < len(chosen):
        picked = {q["id"] for q in rng.sample(chosen, count)}
        chosen = [q for q in chosen if q["id"] in picked]
    if shuffle:
        rng.shuffle(chosen)
    out = []
    for q in chosen:
        order = [c["id"] for c in q["choices"]]
        if shuffle:
            rng.shuffle(order)
        out.append({"id": q["id"], "order": order})
    return out


def ask(q: Frozen, order: Sequence[str] | None = None) -> Asked:
    texts = {c["id"]: c["text"] for c in q["choices"]}
    ids = order if order is not None else list(texts)
    return Asked(
        id=q["id"],
        kind=q["kind"],
        prompt=q["prompt"],
        choices=[AskedChoice(id=i, text=texts[i]) for i in ids if i in texts],
    )


def is_right(q: Frozen, given: AnswerIn | None) -> bool:
    if given is None:
        return False
    if q["kind"] == "number":
        return given.number is not None and abs(given.number - q["answer"]) <= (
            q["tolerance"] + 1e-9
        )
    return set(given.choices) == {c["id"] for c in q["choices"] if c["right"]}


def explain(q: Frozen, right: bool) -> QuizResult:
    answer = (
        f"{q['answer']:g}"
        if q["kind"] == "number"
        else "\n".join(c["text"] for c in q["choices"] if c["right"])
    )
    return QuizResult(
        id=q["id"], prompt=q["prompt"], right=right, explanation=q["explanation"], answer=answer
    )


def by_id(frozen: Sequence[Frozen], question_id: str) -> Frozen:
    found = next((q for q in frozen if q["id"] == question_id), None)
    if found is None:
        raise Invalid("This question is not part of the step", code="unknown_question")
    return found
