"""One C1 request in, one C2 answer out (docs/ARCHITECTURE.md §8). No model writes anything here.

Every reply follows the same order: what this person may read, then what fits, then the language.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass

from app.core.db import TenantSession
from app.core.security import utcnow
from app.models import GuideVersion
from app.repositories import knowledge as repo
from app.schemas.contracts import C1ContextRequest, C2KnowledgeResponse, Reason
from app.services.knowledge import delivery, events, people, search
from app.services.knowledge.delivery import Reader

#: C1 field to the list on a guide that it is compared with.
LISTS = {
    "task_id": "task_ids",
    "situation_code": "situation_codes",
    "equipment_model": "equipment_models",
    "asset_id": "asset_ids",
    "zone_id": "zone_ids",
    "workflow_state": "workflow_states",
    "screen_id": "screen_ids",
}
#: An asset and its model are one subject. A guide tied to other equipment does not fit.
EQUIPMENT = ("equipment_model", "asset_id")
#: What to ask for when nothing at all was given.
BASICS = ["task_id", "situation_code", "equipment_model", "query"]


def _listed(version: GuideVersion, key: str) -> set[str]:
    return {c.casefold() for c in getattr(version, LISTS[key])}


def _given(request: C1ContextRequest) -> dict[str, str]:
    return {k: v.casefold() for k in LISTS if (v := getattr(request, k))}


def fits(version: GuideVersion, given: dict[str, str]) -> bool:
    """False when the guide names something else than the request does."""
    for key, value in given.items():
        listed = _listed(version, key)
        if listed and value not in listed:
            return False
    named = [k for k in EQUIPMENT if k in given]
    tied = any(_listed(version, k) for k in EQUIPMENT)
    return not (named and tied and not any(given[k] in _listed(version, k) for k in named))


@dataclass
class Choice:
    version: GuideVersion | None = None
    reason: Reason | None = None
    detail: str = ""
    required: list[str] | None = None


def by_keys(versions: Sequence[GuideVersion], given: dict[str, str]) -> Choice:
    ranked: dict[int, list[GuideVersion]] = {}
    other_situation = False
    for v in versions:
        if not fits(v, {k: x for k, x in given.items() if k != "situation_code"}):
            continue
        matched = {k for k, value in given.items() if value in _listed(v, k)}
        if "situation_code" in given and "situation_code" not in matched:
            other_situation = other_situation or bool(matched)
            continue
        if matched:
            ranked.setdefault(len(matched), []).append(v)
    if not ranked:
        detail = "situation_not_covered" if other_situation else "no_applicable_object"
        return Choice(reason=Reason.NO_APPROVED_MATCH, detail=detail)
    best = ranked[max(ranked)]
    # A guide for one situation or machine answers only when that is named.
    open_ = [v for v in best if not _unnamed(v, given)]
    if len(open_) == 1:
        return Choice(open_[0])
    if not open_:
        missing = sorted({k for v in best for k in _unnamed(v, given)}, key=list(LISTS).index)
        return Choice(None, Reason.AMBIGUOUS_CONTEXT, "missing_context", missing)
    return Choice(None, Reason.AMBIGUOUS_CONTEXT, "several_objects_apply", _apart(open_, given))


def _unnamed(version: GuideVersion, given: dict[str, str]) -> list[str]:
    out = []
    if version.situation_codes and "situation_code" not in given:
        out.append("situation_code")
    if not any(k in given for k in EQUIPMENT):
        out += [k for k in EQUIPMENT if _listed(version, k)][:1]
    return out


def _apart(versions: Sequence[GuideVersion], given: dict[str, str]) -> list[str]:
    """The keys that would tell these guides apart. A question always can."""
    out = [
        k for k in LISTS if k not in given and len({frozenset(_listed(v, k)) for v in versions}) > 1
    ]
    return [*out, "query"]


def by_question(
    db: TenantSession,
    versions: Sequence[GuideVersion],
    given: dict[str, str],
    request: C1ContextRequest,
) -> Choice:
    assert request.query
    suitable = [v for v in versions if fits(v, given)]
    found = search.find(db, suitable, request.query, request.language)
    if winner := found.winner:
        return Choice(winner.version)
    if found.hits:
        close = [h.version for h in found.close]
        return Choice(None, Reason.AMBIGUOUS_CONTEXT, "ambiguous_match", _apart(close, given))
    detail = "unknown_code" if found.unknown_code else "no_confident_match"
    return Choice(reason=Reason.NO_APPROVED_MATCH, detail=detail)


def _choose(db: TenantSession, reader: Reader, request: C1ContextRequest) -> Choice:
    given = _given(request)
    if not given and not request.query:
        return Choice(None, Reason.AMBIGUOUS_CONTEXT, "missing_context", BASICS)
    live = repo.effective(db, utcnow())
    mine = [v for v in live if reader.may_read(v)]

    pick: Callable[[Sequence[GuideVersion]], Choice]
    if request.query:
        pick = lambda versions: by_question(db, versions, given, request)  # noqa: E731
    else:
        pick = lambda versions: by_keys(versions, given)  # noqa: E731
    choice = pick(mine)
    if choice.version or choice.reason is not Reason.NO_APPROVED_MATCH:
        return choice
    stopped = [v for v in delivery.stopped(db, live) if reader.may_read(v)]
    if stopped and (gone := pick(stopped).version):
        return Choice(reason=Reason.WITHDRAWN, detail=gone.state)
    if not request.query:
        # The caller named exact keys, so "not for you" says nothing it did not already know.
        others = [v for v in live if not reader.may_read(v)]
        if others and pick(others).reason is not Reason.NO_APPROVED_MATCH:
            return Choice(reason=Reason.RESTRICTED_ROLE, detail="role_not_permitted")
    return choice


def resolve(
    db: TenantSession, reader: Reader, request: C1ContextRequest, *, channel: str
) -> C2KnowledgeResponse:
    people.check_language(request.language)
    if request.tenant_id != db.tenant_id:
        reply = delivery.no(request.request_id, Reason.RESTRICTED_ROLE, "tenant_mismatch")
    else:
        choice = _choose(db, reader, request)
        if choice.version:
            reply = delivery.answer(db, choice.version, request.language, request.request_id)
        else:
            assert choice.reason
            reply = delivery.no(
                request.request_id, choice.reason, choice.detail, required=choice.required
            )
    events.record(db, reader, request, reply, channel=channel)
    return reply
