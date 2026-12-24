"""What must be finished before what: prerequisites and the order of courses in each path."""

from __future__ import annotations

import itertools
import uuid
from collections.abc import Mapping, Sequence

from app.core.db import TenantSession
from app.core.errors import Invalid
from app.repositories import identity
from app.repositories import learn as repo

type Edges = Mapping[uuid.UUID, set[uuid.UUID]]


def has_cycle(needs: Edges) -> bool:
    open_: set[uuid.UUID] = set()
    clear: set[uuid.UUID] = set()
    for start in needs:
        stack = [(start, iter(needs.get(start, ())))]
        if start in clear:
            continue
        open_.add(start)
        while stack:
            node, rest = stack[-1]
            for nxt in rest:
                if nxt in open_:
                    return True
                if nxt not in clear:
                    open_.add(nxt)
                    stack.append((nxt, iter(needs.get(nxt, ()))))
                    break
            else:
                stack.pop()
                open_.discard(node)
                clear.add(node)
    return False


def joined(
    prerequisites: Edges, paths: Mapping[uuid.UUID, Sequence[uuid.UUID]]
) -> dict[uuid.UUID, set[uuid.UUID]]:
    out = {k: set(v) for k, v in prerequisites.items()}
    for courses in paths.values():
        for before, after in itertools.pairwise(courses):
            out.setdefault(after, set()).add(before)
    return out


def lock(db: TenantSession) -> None:
    """One change to the graph at a time, or two harmless changes could close a cycle together."""
    identity.organisation(db, lock=True)


def check(db: TenantSession) -> None:
    db.flush()
    if has_cycle(joined(repo.prerequisites(db), repo.path_courses(db))):
        raise Invalid("These courses would wait for each other", code="cycle")


def waits_for(
    db: TenantSession, user_id: uuid.UUID, course_ids: Sequence[uuid.UUID], done: set[uuid.UUID]
) -> dict[uuid.UUID, set[uuid.UUID]]:
    """For each course, what this person still has to finish first."""
    mine = {m.path_id for m in repo.path_members(db, user_id=user_id)}
    needs = joined(repo.prerequisites(db), repo.path_courses(db, mine) if mine else {})
    return {c: needs.get(c, set()) - done for c in course_ids}
