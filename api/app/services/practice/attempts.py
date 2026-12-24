"""Practising. The server holds the place, so no outcome is sent before a choice is made."""

from __future__ import annotations

import uuid
from collections.abc import Sequence

from app.core.db import TenantSession
from app.core.errors import Conflict, Invalid, NotFound
from app.core.principal import Principal
from app.core.security import utcnow
from app.models import ScenarioAttempt, ScenarioVersion
from app.repositories import practice as store
from app.repositories import rows
from app.schemas import practice as p
from app.services.knowledge import delivery
from app.services.knowledge.delivery import Reader
from app.services.practice import scoring
from app.services.practice.citations import Shelf, readable
from app.services.practice.scenarios import body_of


def _record(found: tuple[int, int | None, bool] | None) -> p.ModeRecord:
    n, best, passed = found or (0, None, False)
    return p.ModeRecord(attempts=n, best=best, passed=passed)


def home(db: TenantSession, who: Principal) -> list[p.PracticeCard]:
    me, shelf, own = delivery.reader(db, who), Shelf(db), store.records(db, who.user_id)
    out = []
    for v in store.versions(db, None, "published"):
        body = body_of(v)
        if not readable(shelf, body, me):
            continue
        out.append(
            p.PracticeCard(
                id=v.scenario_id, title=v.title, language=v.language, situation=body.situation,
                paused=bool(shelf.changed(v, body)),
                unseen=body.independent_start not in (None, body.start),
                assisted=_record(own.get((v.scenario_id, "assisted"))),
                independent=_record(own.get((v.scenario_id, "independent"))),
            )
        )  # fmt: skip
    return sorted(out, key=lambda x: x.title.casefold())


def _open_to(
    db: TenantSession, who: Principal, v: ScenarioVersion
) -> tuple[p.ScenarioBody, Shelf, Reader]:
    """The scenario may be practised by this person, now."""
    body, shelf, me = body_of(v), Shelf(db), delivery.reader(db, who)
    if not readable(shelf, body, me):
        raise NotFound("Scenario not found")
    if v.state != "published":
        raise Conflict("A newer version is in use. Start again.", code="scenario_changed")
    if shelf.changed(v, body):
        raise Conflict("The guidance behind this changed. It is being checked.", code="paused")
    return body, shelf, me


def start(db: TenantSession, who: Principal, scenario_id: uuid.UUID, mode: p.Mode) -> p.AttemptOut:
    """Goes on with an open attempt if there is one."""
    v = next(iter(store.versions(db, [scenario_id], "published")), None)
    if v is None:
        raise NotFound("Scenario not found")
    body, shelf, me = _open_to(db, who, v)
    # One at a time for each version, so that two taps do not make two attempts.
    rows.one(db, ScenarioVersion, v.id, lock=True)
    row = store.open_attempt(db, who.user_id, v.id, mode)
    if row is None:
        row = ScenarioAttempt(
            id=uuid.uuid4(), tenant_id=db.tenant_id, version_id=v.id, user_id=who.user_id,
            mode=mode, state="open", choices=[], hints=0, hinted=False, results=[],
            started_at=utcnow(),
        )  # fmt: skip
        db.add(row)
        db.flush()
    return _view(shelf, me, v, body, row)


def _own(
    db: TenantSession, who: Principal, attempt_id: uuid.UUID, *, lock: bool = False
) -> tuple[ScenarioAttempt, ScenarioVersion]:
    row = rows.one(db, ScenarioAttempt, attempt_id, lock=lock)
    if row is None or row.user_id != who.user_id:
        raise NotFound("Attempt not found")
    v = rows.one(db, ScenarioVersion, row.version_id)
    assert v is not None
    return row, v


def shown(db: TenantSession, who: Principal, attempt_id: uuid.UUID) -> p.AttemptOut:
    row, v = _own(db, who, attempt_id)
    body, shelf, me = body_of(v), Shelf(db), delivery.reader(db, who)
    if row.state == "open":
        _open_to(db, who, v)
    return _view(shelf, me, v, body, row)


def _going(row: ScenarioAttempt) -> None:
    if row.state != "open":
        raise Conflict("This attempt is over", code="attempt_over")


def hint(db: TenantSession, who: Principal, attempt_id: uuid.UUID) -> p.AttemptOut:
    row, v = _own(db, who, attempt_id, lock=True)
    _going(row)
    body, shelf, me = _open_to(db, who, v)
    here = scoring.walk(body, "assisted", row.choices).scene if row.mode == "assisted" else None
    if here is None or not here.hint:
        raise Conflict("There is no hint here", code="no_hint")
    if not row.hinted:
        row.hinted, row.hints = True, row.hints + 1
        db.flush()
    return _view(shelf, me, v, body, row)


def choose(
    db: TenantSession, who: Principal, attempt_id: uuid.UUID, choice: str, after: int
) -> p.AttemptOut:
    row, v = _own(db, who, attempt_id, lock=True)
    if after < len(row.choices) and row.choices[after] == choice:
        return _view(Shelf(db), delivery.reader(db, who), v, body_of(v), row)  # sent twice
    _going(row)
    if after != len(row.choices):
        raise Conflict("You already chose here", code="already_chosen")
    body, shelf, me = _open_to(db, who, v)
    mode: p.Mode = "independent" if row.mode == "independent" else "assisted"
    try:
        way = scoring.walk(body, mode, [*row.choices, choice])
    except scoring.NotAWay as e:
        raise Invalid("This choice is not offered here", code="unknown_choice") from e
    row.choices, row.hinted = [*row.choices, choice], False
    if way.scene is None:
        found = scoring.score(body, [c for _, c in way.steps])
        row.state, row.finished_at = "finished", utcnow()
        row.score, row.passed = found.percent, found.passed
        row.results = [{"rule": r.rule, "state": r.state, "by": r.by} for r in found.rules]
    db.flush()
    return _view(shelf, me, v, body, row)


def tried(db: TenantSession, who: Principal, version_id: uuid.UUID, body: p.TryOut) -> p.AttemptOut:
    """An author or reviewer walks through a version. Nothing is kept."""
    v = rows.one(db, ScenarioVersion, version_id)
    if v is None:
        raise NotFound("Scenario not found")
    doc = body_of(v)
    try:
        way = scoring.walk(doc, body.mode, body.choices)
    except scoring.NotAWay as e:
        raise Invalid("This choice is not offered here", code="unknown_choice") from e
    over = way.scene is None
    if over and not body.choices:
        raise Invalid("Choose where it starts first", code="no_start")
    row = ScenarioAttempt(
        version_id=v.id, mode=body.mode, state="finished" if over else "open",
        choices=list(body.choices), hinted=body.mode == "assisted", results=[],
    )  # fmt: skip
    if over:
        found = scoring.score(doc, [c for _, c in way.steps])
        row.score, row.passed = found.percent, found.passed
        row.results = [{"rule": r.rule, "state": r.state, "by": r.by} for r in found.rules]
    return _view(Shelf(db), delivery.reader(db, who), v, doc, row)


# ---------------------------------------------------------------------------- what to show


def _view(
    shelf: Shelf, me: Reader, v: ScenarioVersion, body: p.ScenarioBody, row: ScenarioAttempt
) -> p.AttemptOut:
    mode: p.Mode = "independent" if row.mode == "independent" else "assisted"
    way = scoring.walk(body, mode, row.choices)
    told = mode == "assisted" or row.state == "finished"
    here = way.scene if row.state == "open" else None
    return p.AttemptOut(
        id=row.id, scenario_id=v.scenario_id, title=v.title, language=v.language,
        situation=body.situation, mode=mode, state=row.state,
        said=[
            p.Said(scene=x.text, choice=c.text, feedback=c.feedback if told else None)
            for x, c in way.steps
        ],
        scene=p.SceneShown(
            text=here.text, choices=[p.ChoiceShown(key=c.key, text=c.text) for c in here.choices],
            has_hint=mode == "assisted" and bool(here.hint),
            hint=here.hint if row.hinted and here.hint else None,
        )
        if here
        else None,
        result=_result(shelf, me, v, body, row) if row.state == "finished" else None,
    )  # fmt: skip


def _result(
    shelf: Shelf, me: Reader, v: ScenarioVersion, body: p.ScenarioBody, row: ScenarioAttempt
) -> p.ScoreOut:
    assert row.score is not None and row.passed is not None
    rules = {r.key: r for r in body.rules}
    changed = shelf.changed(v, body)

    def one(kept: dict[str, object]) -> p.RuleResult:
        rule = rules[str(kept["rule"])]
        cited = shelf.cite(rule, v.language, me).model_copy(update={"changed": rule.key in changed})
        return p.RuleResult.model_validate(
            {"text": rule.text, "critical": rule.critical, "state": kept["state"],
             "by": kept["by"], "guidance": cited}
        )  # fmt: skip

    results: Sequence[p.RuleResult] = [one(x) for x in row.results]
    return p.ScoreOut(
        score=row.score, passed=row.passed, pass_mark=body.pass_mark, rules=list(results)
    )
