"""How a task stands: one label, what the reader may do with it, and the progress of a project."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from datetime import date

from app.core.principal import Principal
from app.models import ProjectTask
from app.schemas import studio as s
from app.schemas.knowledge import fields
from app.services.studio.calendar import Calendar

#: Working days before the due date from which a task is at risk.
SOON = 2


def refs(t: ProjectTask) -> set[str]:
    return {r for r in (t.owner_ref, t.reviewer_ref, t.done_by_ref) if r}


def late(t: ProjectTask, today: date) -> bool:
    return t.done_at is None and t.due_on is not None and t.due_on < today


def soon(t: ProjectTask, cal: Calendar, today: date) -> bool:
    return t.done_at is None and t.due_on is not None and cal.back(t.due_on, SOON) <= today


def status(t: ProjectTask, cal: Calendar, today: date) -> str:
    """The first rule that fits wins (CLIENT_LIFECYCLE §3)."""
    if t.done_at:
        return "done"
    if late(t, today):
        return "overdue"
    if t.state in ("review", "rework"):
        return t.state
    if t.state == "held" or soon(t, cal, today):
        return "risk"
    return "doing" if t.state == "doing" else "todo"


def waits_for(needed: Iterable[ProjectTask]) -> list[ProjectTask]:
    return [x for x in needed if x.done_at is None]


def too_early(t: ProjectTask, needed: Iterable[ProjectTask]) -> bool:
    """Planned to start before something it waits for is due."""
    begins = t.starts_on or t.due_on
    return (
        t.done_at is None
        and begins is not None
        and any(x.due_on and x.due_on > begins for x in waits_for(needed))
    )


def steps(t: ProjectTask, who: Principal, needed: Iterable[ProjectTask] = ()) -> list[s.TaskStep]:
    reviewer = t.reviewer_ref == who.actor_ref
    if t.done_at:
        return ["reopen"]
    if waits_for(needed):
        if t.state == "review":
            return ["return"] if reviewer else []
        return [] if t.state == "held" else ["hold"]
    if t.state == "review":
        return ["approve", "return"] if reviewer else ["start"]
    out: list[s.TaskStep] = ["start"]
    if t.state != "held":
        out.append("hold")
    if t.reviewer_ref is None:
        out.append("finish")
    elif not reviewer:
        out.append("send")
    return out


def shown(
    t: ProjectTask, who: Principal, names: dict[str, str], cal: Calendar, today: date,
    needed: Sequence[ProjectTask] = (), files: int = 0,
) -> s.StudioTaskOut:  # fmt: skip
    return s.StudioTaskOut.model_validate(
        {
            **fields(s.StudioTaskOut, t),
            "owner": names.get(t.owner_ref or ""),
            "reviewer": names.get(t.reviewer_ref or ""),
            "progress": 100 if t.done_at else t.progress,
            "status": status(t, cal, today),
            "steps": steps(t, who, needed),
            "needs": [x.id for x in needed],
            "waits_for": [x.title for x in waits_for(needed)],
            "too_early": too_early(t, needed),
            "files": files,
            "done": t.done_at is not None,
            "done_by": names.get(t.done_by_ref or ""),
            "overdue": late(t, today),
        }
    )


def progress(tasks: Sequence[ProjectTask]) -> tuple[int | None, int]:
    """Finished hours of all estimated hours, rounded down so that 100 means everything."""
    total = sum(t.hours or 0 for t in tasks)
    done = sum(t.hours or 0 for t in tasks if t.done_at)
    return (int(100 * done / total) if total else None, sum(t.hours is None for t in tasks))


def left(tasks: Iterable[ProjectTask]) -> float:
    return round(sum((t.hours or 0) * (100 - t.progress) / 100 for t in tasks), 1)
