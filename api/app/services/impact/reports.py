"""The four levels: reaction, learning, behaviour and results.

Everything is counted from the source records when somebody asks. Nothing here is stored.
"""

from __future__ import annotations

import uuid
from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence
from datetime import timedelta
from statistics import StatisticsError, correlation, fmean
from typing import Any

from app.core.config import get_settings
from app.core.db import TenantSession
from app.core.security import utcnow
from app.models import Enrolment, Observation, StepAttempt
from app.repositories import impact as store
from app.repositories import learn as repo
from app.schemas import impact as s
from app.services.impact import definitions, periods
from app.services.impact.periods import Period
from app.services.impact.privacy import enough, protect
from app.services.learn import courses

AROUND = timedelta(days=30)
#: Below this, how well a question separates people is chance.
SEPARATES_FROM = 20


def _minimum() -> int:
    return get_settings().min_cell_size


def _percent(part: float, whole: float) -> int:
    return round(100 * part / whole)


# ---------------------------------------------------------------------------- reaction


def survey_results(
    questions: Iterable[dict[str, Any]], answers: Sequence[dict[str, Any]], minimum: int
) -> list[s.SurveyResult]:
    out = []
    for q in questions:
        given = [a[q["key"]] for a in answers if q["key"] in a]
        shown = len(given) >= minimum
        rating = q["kind"] == "rating"
        counts = Counter(given) if rating else Counter()
        spread = protect({i: counts[i] for i in range(1, 6)}, minimum).cells if rating else {}
        out.append(
            s.SurveyResult(
                key=q["key"], kind=q["kind"], text=q["text"], answers=enough(len(given), minimum),
                mean=round(fmean(given), 1) if shown and rating else None,
                spread=list(spread.values()),
                # In the order of the alphabet: the order of arrival would be a trace.
                comments=sorted(given, key=str.casefold) if shown and not rating else [],
            )
        )  # fmt: skip
    return out


# ---------------------------------------------------------------------------- learning


def _in(period: Period, attempts: Iterable[StepAttempt]) -> list[StepAttempt]:
    return [a for a in attempts if a.finished_at and period.start <= a.finished_at < period.end]


def _gain(
    db: TenantSession, period: Period, steps: Sequence[Any], attempts: Sequence[StepAttempt],
    minimum: int,
) -> s.Gain:  # fmt: skip
    kind = {x.id: x.body.get("measures", "") for x, _, _ in steps}
    scores: dict[uuid.UUID, dict[str, list[StepAttempt]]] = defaultdict(lambda: defaultdict(list))
    for a in attempts:
        if a.score is not None and kind.get(a.step_id):
            scores[a.enrolment_id][kind[a.step_id]].append(a)
    pairs = {
        e: v
        for e, v in scores.items()
        if v["before"] and v["after"] and _in(period, v["after"])
    }  # fmt: skip
    person = {e.id: e.user_id for e in store.some(db, Enrolment, pairs).values()}
    # Somebody who took the course twice counts once, with the later round.
    latest: dict[uuid.UUID, dict[str, list[StepAttempt]]] = {}
    for e, v in sorted(pairs.items(), key=lambda p: max(a.changed_at for a in p[1]["after"])):
        latest[person[e]] = v
    if len(latest) < minimum:
        return s.Gain(people=enough(len(latest), minimum), before=None, after=None)

    def mean(side: str) -> int:
        return round(100 * fmean(fmean(a.score or 0 for a in v[side]) for v in latest.values()))

    return s.Gain(people=len(latest), before=mean("before"), after=mean("after"))


def item_result(
    right: Sequence[bool], rest: Sequence[float], minimum: int
) -> tuple[int | None, float | None, list[str]]:
    """The share that was right, how the question separates people, and what looks wrong."""
    if len(right) < minimum:
        return None, None, []
    share = _percent(sum(right), len(right))
    separates = None
    if len(right) >= SEPARATES_FROM:
        try:
            separates = round(correlation([float(r) for r in right], list(rest)), 2)
        except StatisticsError:  # everybody did the same
            separates = None
    signs = []
    if len(right) >= SEPARATES_FROM:
        if share >= 95:
            signs.append("too_easy")
        elif share <= 30:
            signs.append("too_hard")
        if separates is not None and separates < 0.1:
            signs.append("misleading")
    return share, separates, signs


def _items(
    steps: Sequence[Any], attempts: Sequence[StepAttempt], minimum: int
) -> list[s.ItemResult]:
    by_step: dict[uuid.UUID, list[dict[str, bool]]] = defaultdict(list)
    for a in attempts:
        if marks := a.state.get("right"):
            by_step[a.step_id].append(marks)
    out = []
    for step, number, _ in steps:
        rows = by_step.get(step.id, [])
        for q in step.frozen if rows else ():
            own = [r for r in rows if q["id"] in r]
            if not own:
                continue
            right = [r[q["id"]] for r in own]
            rest = [fmean([v for k, v in r.items() if k != q["id"]] or [0]) for r in own]
            share, separates, signs = item_result(right, rest, minimum)
            out.append(
                s.ItemResult(
                    step=step.title, version=number, prompt=q["prompt"],
                    answers=enough(len(own), minimum), right=share, separates=separates,
                    signs=signs,
                )
            )  # fmt: skip
    return out


# ---------------------------------------------------------------------------- behaviour


def _observed(
    db: TenantSession, period: Period, course_id: uuid.UUID, minimum: int
) -> list[s.ObservedList]:
    lists = store.checklists(db, course_id)
    rows = store.observed(db, [c.id for c in lists], period.first, period.last)
    finished = store.finished_on(db, course_id, {r.user_id for r in rows})

    def side(found: Iterable[Observation], key: str) -> tuple[s.Count, int | None]:
        last = {r.user_id: r.results[key] for r in found if r.results.get(key) in ("yes", "no")}
        if len(last) < minimum:
            return enough(len(last), minimum), None
        return len(last), _percent(sum(v == "yes" for v in last.values()), len(last))

    out = []
    for c in lists:
        own = [r for r in rows if r.checklist_id == c.id]
        if not own and c.archived_at:
            continue
        # On the day itself nobody knows which came first, so that day counts as before.
        after = [
            r
            for r in own
            if (at := finished.get(r.user_id)) and r.day > at.astimezone(period.zone).date()
        ]
        before = [r for r in own if r not in after]
        items = []
        for i in c.items:
            (n1, yes1), (n2, yes2) = side(before, i["key"]), side(after, i["key"])
            items.append(
                s.ObservedItem(
                    text=i["text"], people_before=n1, before=yes1, people_after=n2, after=yes2
                )
            )
        out.append(s.ObservedList(title=c.title, language=c.language, items=items))
    return out


def _transfer(
    db: TenantSession, period: Period, course_id: uuid.UUID, minimum: int
) -> s.Transfer:  # fmt: skip
    guides = store.course_guides(db, course_id)
    last = min(period.end, utcnow() - AROUND)
    rows = store.used_guides(db, course_id, guides, period.start, last, AROUND) if guides else []

    def used(answers: list[bool]) -> s.Count:
        counts = {True: sum(answers), False: len(answers) - sum(answers)}
        return protect(counts, minimum).cells[True]

    return s.Transfer(
        guides=len(guides), people=enough(len(rows), minimum),
        used_before=used([b for _, b, _ in rows]), used_after=used([a for _, _, a in rows]),
    )  # fmt: skip


# ---------------------------------------------------------------------------- results


def _kpis(db: TenantSession, period: Period, course_id: uuid.UUID) -> list[s.KpiResult]:
    rows = store.kpis(db, course_id)
    end = period.last.replace(day=1)
    first = end.replace(year=end.year - 1)
    values = store.kpi_values(db, [k.id for k in rows], first, end)
    return [
        s.KpiResult(
            name=k.name, unit=k.unit, better=k.better,
            values=[s.KpiPoint(month=v.month, value=v.value) for v in values.get(k.id, [])],
        )
        for k in rows
    ]  # fmt: skip


# ---------------------------------------------------------------------------- the reports


def course(db: TenantSession, course_id: uuid.UUID, quarter: str | None) -> s.CourseReport:
    row, period, minimum = courses.get(db, course_id), periods.period(db, quarter), _minimum()
    version = courses.published(db, course_id) or courses.newest(db, course_id)
    started = store.rounds(db, "started_at", period.start, period.end).get(row.id, 0)
    departments = store.departments(db, row.id, period.start, period.end)
    completed = protect(departments, minimum)
    survey = store.survey(db, row.id)
    answers = store.survey_answers(db, period.first, period.last, row.id).get(row.id, [])
    steps = store.quiz_steps(db, row.id)
    attempts = store.first_attempts(db, [x.id for x, _, _ in steps])
    return s.CourseReport(
        id=row.id, title=version.title, language=version.language, quarter=period.name,
        started=enough(started, minimum), completed=completed.total,
        departments=[
            s.GroupCount(name=k, people=n)
            for k, n in sorted(completed.cells.items(), key=lambda p: (p[0] is None, p[0] or ""))
        ],
        survey=survey_results(survey.questions if survey else [], answers, minimum),
        gain=_gain(db, period, steps, attempts, minimum),
        items=_items(steps, _in(period, attempts), minimum),
        observed=_observed(db, period, row.id, minimum),
        transfer=_transfer(db, period, row.id, minimum),
        kpis=_kpis(db, period, row.id), minimum=minimum,
        definitions=definitions.texts(
            minimum, "period", "hidden", "started", "completed", "departments", "survey", "gain",
            "items", "observed", "transfer", "kpis",
        ),
    )  # fmt: skip


def overview(db: TenantSession, quarter: str | None) -> s.ImpactOverview:
    """No total of people: it would tell what a hidden course holds."""
    period, minimum = periods.period(db, quarter), _minimum()
    started = store.rounds(db, "started_at", period.start, period.end)
    completed = store.rounds(db, "completed_at", period.start, period.end)
    answers = store.survey_answers(db, period.first, period.last)
    steps: dict[uuid.UUID, list[Any]] = defaultdict(list)
    for found in store.quiz_steps(db):
        if found[0].body.get("measures"):
            steps[found[2]].append(found)
    attempts: dict[uuid.UUID, list[StepAttempt]] = defaultdict(list)
    for a in store.first_attempts(db, [x.id for rows in steps.values() for x, _, _ in rows]):
        attempts[a.step_id].append(a)
    rows = []
    for v in repo.versions(db, None, "published"):
        own = steps.get(v.course_id, [])
        gain = _gain(db, period, own, [a for x, _, _ in own for a in attempts[x.id]], minimum)
        survey = store.survey(db, v.course_id) if v.course_id in answers else None
        ratings = [
            r.mean
            for r in survey_results(
                survey.questions if survey else [], answers.get(v.course_id, []), minimum
            )
            if r.mean is not None
        ]
        rows.append(
            s.CourseImpact(
                id=v.course_id, title=v.title, language=v.language,
                started=enough(started.get(v.course_id, 0), minimum),
                completed=enough(completed.get(v.course_id, 0), minimum),
                rating=round(fmean(ratings), 1) if ratings else None,
                gain=None if gain.before is None or gain.after is None
                else gain.after - gain.before,
            )
        )  # fmt: skip
    outcomes = store.outcomes(db, period.start, period.end)
    needs = store.needs(db, period.start, period.end)
    return s.ImpactOverview(
        quarter=period.name, quarters=periods.offered(db), until=period.last,
        answered=outcomes.get("answer", 0), unanswered=sum(n for *_, n in needs),
        courses=sorted(rows, key=lambda r: r.title.casefold()),
        needs=[
            s.NeedGroup(reason=reason, about=about, language=language, times=n)
            for reason, about, language, n in needs[:50]
        ],
        minimum=minimum,
        definitions=definitions.texts(
            minimum, "period", "hidden", "started", "completed", "survey", "gain", "answers",
            "needs",
        ),
    )  # fmt: skip
