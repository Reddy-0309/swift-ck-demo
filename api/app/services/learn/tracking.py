"""What packages report, judged by the server. Used by the content gateway.

This module runs next to code that strangers wrote. It imports nothing that needs a platform
secret, and its database role can only write attempts, item states and flags.

A result is never refused because it looks wrong. It is flagged, and a person decides.
"""

from __future__ import annotations

import math
import re
import secrets
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select

from app.core.db import TenantSession
from app.core.errors import Invalid, Unauthenticated
from app.core.security import sha256_hex, utcnow
from app.models import Courseware, LaunchSession, PackageState, StepAttempt
from app.repositories import learn as repo

CODE_SECONDS = 60
#: A launch ends this long after the signed-in app last asked to keep it.
LAUNCH_MINUTES = 15
MAX_VALUES, MAX_VALUE, MAX_TOTAL = 3000, 65_536, 700_000
#: What one item may have to finish faster than, without being asked about it.
LEAST_SECONDS, LEAST_SHARE = 10, 0.2
SLACK_SECONDS = 60

type Item = Mapping[str, Any]


# ---------------------------------------------------------------------------- opening


def make_secret(tenant_id: str, launch_id: uuid.UUID) -> tuple[str, str]:
    """A code or cookie, and the hash that is stored. It names its tenant, so RLS applies."""
    secret = secrets.token_urlsafe(32)
    return f"{tenant_id}.{launch_id}.{secret}", sha256_hex(secret)


def split_secret(value: str) -> tuple[str, uuid.UUID, str] | None:
    parts = value.split(".")
    if len(value) > 300 or len(parts) != 3:
        return None
    try:
        return parts[0], uuid.UUID(parts[1]), sha256_hex(parts[2])
    except ValueError:
        return None


@dataclass(frozen=True)
class Opened:
    launch: LaunchSession
    ware: Courseware


def _refused() -> Unauthenticated:
    return Unauthenticated("This package is closed. Open it again from the course.")


def redeem(db: TenantSession, launch_id: uuid.UUID, code_hash: str, label: str) -> str:
    """Swap a code for a cookie. A code works once, for a minute, on its own host name."""
    now = utcnow()
    launch = repo.one(db, LaunchSession, launch_id, lock=True)
    if (
        launch is None
        or not secrets.compare_digest(launch.code_hash, code_hash)
        or launch.opened_at is not None
        or launch.ended_at is not None
        or launch.code_expires_at <= now
    ):
        raise _refused()
    ware = repo.one(db, Courseware, launch.courseware_id)
    if ware is None or not secrets.compare_digest(ware.label, label):
        raise _refused()
    cookie, launch.cookie_hash = make_secret(db.tenant_id, launch.id)
    launch.opened_at = now
    db.flush()
    return cookie


def opened(db: TenantSession, launch_id: uuid.UUID, cookie_hash: str, label: str) -> Opened:
    launch = repo.one(db, LaunchSession, launch_id)
    if (
        launch is None
        or launch.cookie_hash is None
        or not secrets.compare_digest(launch.cookie_hash, cookie_hash)
        or launch.ended_at is not None
        or launch.expires_at <= utcnow()
    ):
        raise _refused()
    ware = repo.one(db, Courseware, launch.courseware_id)
    if ware is None or not secrets.compare_digest(ware.label, label):
        raise _refused()
    return Opened(launch, ware)


# ---------------------------------------------------------------------------- reading values


def number(value: object) -> float | None:
    try:
        n = float(str(value).strip())
    except ValueError:
        return None
    return n if math.isfinite(n) else None


def seconds_of(value: str) -> int | None:
    """SCORM 1.2 writes 0001:02:03.4 and SCORM 2004 writes PT1H2M3.4S."""
    value = value.strip()
    if m := re.fullmatch(r"(\d{1,4}):([0-5]?\d):([0-5]?\d(?:\.\d{1,3})?)", value):
        return int(int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3]))
    m = re.fullmatch(
        r"P(?:(\d{1,3})Y)?(?:(\d{1,3})M)?(?:(\d{1,5})D)?"
        r"(?:T(?:(\d{1,6})H)?(?:(\d{1,8})M)?(?:(\d{1,9}(?:\.\d{1,3})?)S)?)?",
        value,
    )
    if not m or value in ("P", "PT"):
        return None
    years, months, days, hours, minutes = (int(x or 0) for x in m.groups()[:5])
    whole_days = years * 365 + months * 30 + days
    return int(whole_days * 86400 + hours * 3600 + minutes * 60 + float(m[6] or 0))


@dataclass
class Report:
    completed: bool = False
    passed: bool | None = None
    score: float | None = None
    seconds: int = 0
    impossible: bool = False


def _score(
    raw: float | None, low: float | None, high: float | None, scaled: float | None
) -> tuple[float | None, bool]:
    """Between 0 and 1, and whether the numbers cannot be true."""
    if scaled is not None:
        return (None, True) if not -1 <= scaled <= 1 else (max(0.0, scaled), False)
    if raw is None:
        return None, False
    low, high = low if low is not None else 0.0, high if high is not None else 100.0
    if high <= low or not low <= raw <= high:
        return None, True
    return (raw - low) / (high - low), False


def read_scorm(standard: str, item: Item, values: Mapping[str, str]) -> Report:
    get = values.get
    out = Report()
    if standard == "scorm12":
        status = get("cmi.core.lesson_status", "")
        raw = number(get("cmi.core.score.raw", ""))
        out.score, out.impossible = _score(
            raw, number(get("cmi.core.score.min", "")), number(get("cmi.core.score.max", "")), None
        )
        out.completed = status in ("passed", "completed", "failed")
        out.passed = {"passed": True, "failed": False}.get(status)
        if item.get("mastery") is not None and raw is not None and out.completed:
            out.passed = raw >= item["mastery"]
        out.seconds = seconds_of(get("cmi.core.session_time", "")) or 0
        return out
    scaled = number(get("cmi.score.scaled", ""))
    out.score, out.impossible = _score(
        number(get("cmi.score.raw", "")),
        number(get("cmi.score.min", "")),
        number(get("cmi.score.max", "")),
        scaled,
    )
    out.completed = get("cmi.completion_status") == "completed"
    measure = number(get("cmi.progress_measure", ""))
    if item.get("threshold") is not None and measure is not None:
        out.completed = measure >= item["threshold"]
    out.passed = {"passed": True, "failed": False}.get(get("cmi.success_status", ""))
    if item.get("mastery") is not None and scaled is not None:
        out.passed = scaled >= item["mastery"]
    out.seconds = seconds_of(get("cmi.session_time", "")) or 0
    return out


#: The last part of each verb's address that carries progress.
VERBS = {"passed", "failed", "completed", "mastered", "terminated", "experienced", "initialized"}


def read_statement(statement: Mapping[str, Any], item: Item) -> tuple[str, Report] | None:
    """The verb and result of a statement about this item. Others are accepted and ignored."""
    verb, thing = statement.get("verb"), statement.get("object")
    if not isinstance(verb, dict) or not isinstance(thing, dict) or thing.get("id") != item["id"]:
        return None
    name = str(verb.get("id", "")).rstrip("/").rsplit("/", 1)[-1].lower()
    if name not in VERBS:
        return None
    result = statement.get("result")
    result = result if isinstance(result, dict) else {}
    score = result.get("score")
    score = score if isinstance(score, dict) else {}
    out = Report()
    given = {k: number(score[k]) for k in ("raw", "min", "max", "scaled") if k in score}
    out.score, out.impossible = _score(
        given.get("raw"), given.get("min"), given.get("max"), given.get("scaled")
    )
    if name in ("passed", "mastered") or result.get("success") is True:
        out.passed = True
    if name == "failed" or result.get("success") is False:
        out.passed = False
    if item.get("mastery") is not None and given.get("scaled") is not None and out.passed:
        out.passed = float(given["scaled"] or 0) >= item["mastery"]
    out.completed = name == "completed" or result.get("completion") is True
    return name, out


def moved_on(rule: str | None, *, completed: bool, passed: bool | None) -> bool:
    """cmi5's moveOn. Plain xAPI has none: a pass or a completion is enough."""
    return {
        "Passed": passed is True,
        "Completed": completed,
        "CompletedAndPassed": completed and passed is True,
        "NotApplicable": True,
    }.get(rule or "", completed or passed is True)


# ---------------------------------------------------------------------------- writing


def _state(
    db: TenantSession, launch: LaunchSession, attempt_id: uuid.UUID, item_id: str
) -> PackageState:
    row = db.scalars(
        select(PackageState)
        .where(
            PackageState.tenant_id == db.tenant_id,
            PackageState.attempt_id == attempt_id,
            PackageState.item_id == item_id,
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    ).one_or_none()
    if row is None:
        row = PackageState(
            tenant_id=db.tenant_id, attempt_id=attempt_id, item_id=item_id, values={},
            completed=False, seconds=0, earlier_seconds=0, launch_id=launch.id, seq=0,
        )  # fmt: skip
        db.add(row)
    elif row.launch_id != launch.id:
        row.earlier_seconds, row.launch_id, row.seq = row.seconds, launch.id, 0
    return row


def _attempt(db: TenantSession, launch: LaunchSession) -> StepAttempt | None:
    """Locked first, always: two tabs then take turns instead of overwriting each other."""
    if launch.attempt_id is None:
        return None
    return repo.one(db, StepAttempt, launch.attempt_id, lock=True)


def check_values(values: Mapping[str, str]) -> None:
    if len(values) > MAX_VALUES or sum(len(k) + len(v) for k, v in values.items()) > MAX_TOTAL:
        raise Invalid("Too much data", code="too_much_data")
    for key, value in values.items():
        if not re.fullmatch(r"(cmi|adl)\.[A-Za-z0-9_.]{1,240}", key) or len(value) > MAX_VALUE:
            raise Invalid("Unknown value", code="unknown_value")


def commit(
    db: TenantSession, at: Opened, item: Item, *, seq: int, values: Mapping[str, str]
) -> bool:
    """Save what one SCORM item reported. False: an older report that arrived late, or twice."""
    check_values(values)
    launch, now = at.launch, utcnow()
    attempt = _attempt(db, launch)
    if attempt is None:
        return True  # a preview keeps nothing
    row = _state(db, launch, attempt.id, item["id"])
    if seq <= row.seq:
        return False
    first = row.seq == 0
    if item.get("tracked", True):
        report = read_scorm(at.ware.standard or "scorm12", item, values)
        before = read_scorm(at.ware.standard or "scorm12", item, row.values)
    else:
        report = before = Report(completed=True)
    if not first and (
        report.seconds + 5 < before.seconds or (before.completed and not report.completed)
    ):
        repo.add_flag(db, attempt.id, "went_backwards", now)
    row.seq, row.values = seq, dict(values)
    _apply(db, at, attempt, row, report, row.earlier_seconds + report.seconds, now)
    return True


def record(
    db: TenantSession, at: Opened, item: Item, statements: Sequence[Mapping[str, Any]]
) -> None:
    """Keep the effect of xAPI statements. Time is ours: from opening to the last statement."""
    launch, now = at.launch, utcnow()
    attempt = _attempt(db, launch)
    if attempt is None:
        return
    row = _state(db, launch, attempt.id, item["id"])
    known = dict(row.values)
    report = Report(
        completed=bool(known.get("done")), passed=known.get("passed"), score=known.get("score")
    )
    for statement in statements:
        read = read_statement(statement, item)
        if read is None:
            continue
        _, found = read
        report.completed = report.completed or found.completed
        report.passed = found.passed if found.passed is not None else report.passed
        report.score = found.score if found.score is not None else report.score
        report.impossible = report.impossible or found.impossible
    known |= {"done": report.completed, "passed": report.passed, "score": report.score}
    row.values, row.seq = known, row.seq + 1
    report.completed = moved_on(
        item.get("move_on"), completed=report.completed, passed=report.passed
    )
    spent = int((now - (launch.opened_at or now)).total_seconds())
    _apply(db, at, attempt, row, report, row.earlier_seconds + spent, now)


def _apply(
    db: TenantSession,
    at: Opened,
    attempt: StepAttempt,
    row: PackageState,
    report: Report,
    seconds: int,
    now: datetime,
) -> None:
    row.completed = row.completed or report.completed
    row.passed = (
        True if row.passed else (report.passed if report.passed is not None else row.passed)
    )
    if report.score is not None:
        row.score = max(report.score, row.score or 0.0)
    clock = int((now - attempt.started_at).total_seconds())
    row.seconds = max(row.seconds, min(seconds, clock))
    if report.impossible:
        repo.add_flag(db, attempt.id, "impossible_score", now)
    if seconds > clock + SLACK_SECONDS:
        repo.add_flag(db, attempt.id, "time_exceeds_clock", now)
    db.flush()

    states = {x.item_id: x for x in repo.package_states(db, attempt.id)}
    items = [i["id"] for i in at.ware.items]
    was_done = attempt.completed
    attempt.completed = attempt.completed or all(i in states and states[i].completed for i in items)
    verdicts = {x.passed for x in states.values()} - {None}
    attempt.passed = None if not verdicts else False not in verdicts
    scores = [x.score for x in states.values() if x.score is not None]
    # Half of a package must not set a best score that the whole package would not reach.
    whole = attempt.completed or len(items) == 1
    attempt.score = sum(scores) / len(scores) if scores and whole else None
    attempt.seconds = sum(x.seconds for x in states.values())
    attempt.changed_at, attempt.counted_at = now, None
    least = max(LEAST_SECONDS, at.launch.expected_seconds * LEAST_SHARE)
    if attempt.completed and not was_done and clock < least:
        repo.add_flag(db, attempt.id, "too_fast", now)
    db.flush()


# ---------------------------------------------------------------------------- the xAPI state store


def documents(db: TenantSession, at: Opened, item: Item) -> dict[str, dict[str, str]]:
    if at.launch.attempt_id is None:
        return {}
    for row in repo.package_states(db, at.launch.attempt_id):
        if row.item_id == item["id"]:
            return dict(row.values.get("documents", {}))
    return {}


def save_document(
    db: TenantSession, at: Opened, item: Item, name: str, body: str | None, media_type: str
) -> None:
    attempt = _attempt(db, at.launch)
    if attempt is None:
        return
    row = _state(db, at.launch, attempt.id, item["id"])
    held = dict(row.values.get("documents", {}))
    held.pop(name, None)
    if body is not None:
        held[name] = {"body": body, "type": media_type[:100]}
    if len(held) > 100 or sum(len(d["body"]) for d in held.values()) > MAX_TOTAL:
        raise Invalid("Too much data", code="too_much_data")
    row.values = {**row.values, "documents": held}
    db.flush()


def lifetime(now: datetime) -> datetime:
    return now + timedelta(minutes=LAUNCH_MINUTES)
