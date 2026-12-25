"""Test cases, and runs through all of them on one build and one device."""

from __future__ import annotations

import uuid
from collections import Counter
from collections.abc import Sequence
from typing import Any

from app.core.capabilities import Cap
from app.core.db import TenantSession
from app.core.errors import Conflict, Forbidden, NotFound
from app.core.principal import Principal
from app.core.security import utcnow
from app.models import Build, Deliverable, TestCase, TestResult, TestRun
from app.repositories import quality as repo
from app.repositories import rows
from app.repositories import studio as store
from app.schemas import quality as s
from app.schemas.knowledge import fields
from app.services.knowledge import people
from app.services.studio import builds, defects, projects

# ---------------------------------------------------------------------------- cases


def add_case(
    db: TenantSession, who: Principal, deliverable_id: uuid.UUID, body: s.CaseIn
) -> uuid.UUID:
    projects.open_project(db, projects.deliverable(db, deliverable_id).project_id)
    # The lock keeps two people from getting the same number.
    item = projects.deliverable(db, deliverable_id, lock=True)
    row = TestCase(
        id=uuid.uuid4(), tenant_id=db.tenant_id, deliverable_id=item.id,
        number=repo.last_case(db, item.id) + 1, revision=1, **body.model_dump(),
    )  # fmt: skip
    db.add(row)
    return row.id


def _case(db: TenantSession, case_id: uuid.UUID, version: int) -> TestCase:
    row = rows.one(db, TestCase, case_id)
    if row is None or row.retired_at:
        raise NotFound("Test case not found")
    projects.open_project(db, projects.deliverable(db, row.deliverable_id).project_id)
    row = rows.one(db, TestCase, case_id, lock=True)
    assert row is not None
    projects.fresh(row, version)
    return row


def change_case(db: TenantSession, case_id: uuid.UUID, body: s.CaseChange) -> None:
    row = _case(db, case_id, body.row_version)
    new = body.model_dump(exclude={"row_version"})
    if all(getattr(row, k) == v for k, v in new.items()):
        return
    for k, v in new.items():
        setattr(row, k, v)
    row.revision += 1


def retire_case(db: TenantSession, who: Principal, case_id: uuid.UUID, version: int) -> None:
    """It stays, because old results point at it. The history says who took it away."""
    row = _case(db, case_id, version)
    row.retired_at = utcnow()
    item = projects.deliverable(db, row.deliverable_id)
    projects.note(db, who, item.project_id, "case_retired", item=item.id, number=row.number)


def standing(
    db: TenantSession, build_id: uuid.UUID, cases: Sequence[TestCase]
) -> dict[uuid.UUID, TestResult]:
    """The last result of each case on this build. One for older words does not count."""
    now, out = {c.id: c.revision for c in cases}, dict[uuid.UUID, TestResult]()
    for r in repo.finished_results(db, build_id):
        if now.get(r.case_id) == r.revision:
            out.setdefault(r.case_id, r)
    return out


# ---------------------------------------------------------------------------- runs


def _run_blocked(
    who: Principal, active: bool, newest: Build | None, cases: Sequence[TestCase]
) -> str | None:
    if not active or newest is None:
        return "no_build"
    if newest.status != "ready":
        return "not_ready"
    if who.actor_ref in newest.maker_refs:
        return "own_work"
    return None if cases else "no_cases"


def start(db: TenantSession, who: Principal, build_id: uuid.UUID, body: s.RunIn) -> uuid.UUID:
    build = builds.visible(db, who, build_id)
    projects.open_project(db, projects.deliverable(db, build.deliverable_id).project_id)
    newest = defects.newest(store.builds(db, [build.deliverable_id]))
    if newest is None or newest.id != build.id:
        raise Conflict("There is a newer build", code="build_superseded")
    why = _run_blocked(who, True, newest, repo.cases(db, build.deliverable_id))
    if why == "own_work":
        raise Forbidden("You worked on this, so somebody else must check it", code="own_work")
    if why:
        raise Conflict("Nothing can be tested yet", code=why)
    if repo.open_run(db, build.id, who.actor_ref):
        raise Conflict("Finish the run that you started first", code="run_open")
    row = TestRun(
        id=uuid.uuid4(), tenant_id=db.tenant_id, build_id=build.id, device=body.device,
        by_ref=who.actor_ref, started_at=utcnow(),
    )  # fmt: skip
    db.add(row)
    return row.id


def _run(
    db: TenantSession, run_id: uuid.UUID, who: Principal | None = None
) -> tuple[TestRun, Build, Deliverable]:
    """With a person: to change it, so it is theirs, unfinished and locked."""
    row = rows.one(db, TestRun, run_id)
    if row is None:
        raise NotFound("Test run not found")
    build = rows.one(db, Build, row.build_id)
    assert build is not None
    item = projects.deliverable(db, build.deliverable_id)
    if who:
        projects.open_project(db, item.project_id)
        row = rows.one(db, TestRun, run_id, lock=True)
        assert row is not None
        if row.by_ref != who.actor_ref:
            raise Forbidden("Somebody else does this run", code="not_your_run")
        if row.finished_at:
            raise Conflict("This run is finished", code="run_finished")
    return row, build, item


def record(
    db: TenantSession, who: Principal, run_id: uuid.UUID, case_id: uuid.UUID, body: s.ResultIn
) -> None:
    run, build, item = _run(db, run_id, who)
    case = rows.one(db, TestCase, case_id)
    if case is None or case.deliverable_id != item.id or case.retired_at:
        raise NotFound("Test case not found")
    defect_id = None
    if body.defect:
        defect_id = defects.report(db, who, build.id, body.defect).id
    elif body.defect_id:
        defect_id = defects.met(db, who, body.defect_id, build, body.note).id
    db.flush()
    row = next((r for r in repo.results(db, [run.id]) if r.case_id == case.id), None)
    new = row is None
    if row is None:
        row = TestResult(id=uuid.uuid4(), tenant_id=db.tenant_id, run_id=run.id, case_id=case.id)
    row.revision, row.title, row.steps = case.revision, case.title, case.steps
    row.expected, row.outcome, row.note = case.expected, body.outcome, body.note
    row.defect_id, row.at = defect_id, utcnow()
    if new:
        db.add(row)


def finish(db: TenantSession, who: Principal, run_id: uuid.UUID) -> None:
    run, build, item = _run(db, run_id, who)
    cases = repo.cases(db, item.id)
    found = {(r.case_id, r.revision): r.outcome for r in repo.results(db, [run.id])}
    if not cases or any((c.id, c.revision) not in found for c in cases):
        raise Conflict("Some test cases have no result yet", code="results_missing")
    run.finished_at = utcnow()
    count = Counter(found[(c.id, c.revision)] for c in cases)
    tally: dict[str, Any] = {k: count[k] for k in ("passed", "failed", "blocked")}
    projects.note(
        db, who, item.project_id, "tests_finished", item=item.id, number=build.number, **tally
    )
    projects.event(db, "tests.finished", who, "test_run", run.id, build=build.number, **tally)


# ---------------------------------------------------------------------------- looking


def overview(db: TenantSession, who: Principal, deliverable_id: uuid.UUID) -> s.QualityOut:
    item = projects.deliverable(db, deliverable_id)
    project = projects.get(db, item.project_id)
    found = store.builds(db, [item.id])
    newest, numbers = defects.newest(found), {b.id: b.number for b in found}
    cases, runs = repo.cases(db, item.id), repo.runs(db, item.id)
    last = standing(db, newest.id, cases) if newest else {}
    names = people.names(db, {r.by_ref for r, _ in runs})
    tally: dict[uuid.UUID, Counter[str]] = {r.id: Counter() for r, _ in runs}
    for x in repo.results(db, tally):
        tally[x.run_id][x.outcome] += 1
    qa, active = Cap.QA_SIGNOFF in who.caps, project.state == "active"
    return s.QualityOut(
        project_id=project.id, project=project.title, deliverable_id=item.id,
        deliverable=item.title, newest=defects.newest_out(newest), may_write=qa and active,
        run_blocked=_run_blocked(who, active, newest, cases),
        cases=[
            s.CaseOut.model_validate({**fields(s.CaseOut, c), "last": _last(last.get(c.id))})
            for c in cases
        ],
        runs=[
            s.RunListed.model_validate(
                {
                    **fields(s.RunListed, r), "build": b.number, "by": names.get(r.by_ref),
                    "mine": r.by_ref == who.actor_ref,
                    **{k: tally[r.id][k] for k in ("passed", "failed", "blocked")},
                }
            )
            for r, b in runs
        ],
        defects=defects.listed(db, repo.defects(db, item.id), numbers),
    )  # fmt: skip


def _last(row: TestResult | None) -> dict[str, object] | None:
    return {"outcome": row.outcome, "at": row.at} if row else None


def run_shown(db: TenantSession, who: Principal, run_id: uuid.UUID) -> s.TestRunOut:
    run, build, item = _run(db, run_id)
    project = projects.get(db, item.project_id)
    found = store.builds(db, [item.id])
    newest, numbers = defects.newest(found), {b.id: b.number for b in found}
    known = defects.listed(db, repo.defects(db, item.id), numbers)
    codes = {d.id: d.code for d in known}
    results = {r.case_id: r for r in repo.results(db, [run.id])}
    words: list[tuple[int, TestCase | TestResult, TestResult | None]] = []
    if run.finished_at:
        # What was tested, in the words of that day.
        order = rows.some(db, TestCase, results)
        words = [(order[i].number, r, r) for i, r in results.items()]
    else:
        for c in repo.cases(db, item.id):
            r = results.get(c.id)
            words.append((c.number, c, r if r and r.revision == c.revision else None))
    return s.TestRunOut(
        id=run.id, project_id=project.id, deliverable_id=item.id, deliverable=item.title,
        build_id=build.id, build=build.number, kind=build.kind, address=build.address,
        version=build.version, superseded=newest is not None and newest.id != build.id,
        device=run.device, by=people.names(db, {run.by_ref}).get(run.by_ref),
        started_at=run.started_at, finished_at=run.finished_at,
        may_edit=run.by_ref == who.actor_ref
        and run.finished_at is None
        and project.state == "active",
        cases=[
            s.RunCase(
                case_id=x.case_id if isinstance(x, TestResult) else x.id, number=number,
                title=x.title, steps=x.steps, expected=x.expected,
                result=s.ResultOut.model_validate(
                    {**fields(s.ResultOut, r), "defect": r.defect_id and codes[r.defect_id]}
                )
                if r
                else None,
            )
            for number, x, r in sorted(words, key=lambda w: w[0])
        ],
        known=[d for d in known if d.state != "closed"],
    )  # fmt: skip
