"""The privacy centre. People ask for themselves; client and Swift admins answer."""

from __future__ import annotations

import uuid

from fastapi import APIRouter

from app.api.deps import DB, CurrentUser, HomeDB, needs, signed_in
from app.core.capabilities import Cap
from app.schemas import privacy as s
from app.schemas.identity import CodeOut
from app.schemas.learn import Made
from app.services.privacy import consent, requests, retention

router = APIRouter(prefix="/api", tags=["privacy"])
ANSWER = needs(Cap.PRIVACY_REQUEST, Cap.PRIVACY_MANAGE)
HOLD = needs(Cap.PRIVACY_MANAGE)
KEEP = needs(Cap.RETENTION_MANAGE)


@router.get("/me/privacy", dependencies=signed_in)
def my_requests(who: CurrentUser, db: HomeDB) -> list[s.PrivacyRequestOut]:
    return requests.own(db, who)


@router.post("/me/privacy", status_code=201, dependencies=signed_in)
def ask(body: s.PrivacyAsk, who: CurrentUser, db: HomeDB) -> Made:
    return Made(id=requests.ask(db, who, body))


@router.delete("/me/privacy/{request_id}", status_code=204, dependencies=signed_in)
def take_back(request_id: uuid.UUID, who: CurrentUser, db: HomeDB) -> None:
    requests.take_back(db, who, request_id)


@router.post("/me/privacy/{request_id}/link", dependencies=signed_in)
def my_copy(request_id: uuid.UUID, who: CurrentUser, db: HomeDB) -> s.PrivacyLink:
    return s.PrivacyLink(url=requests.link(db, who, request_id, own_only=True))


@router.get("/privacy/requests", dependencies=ANSWER)
def request_list(who: CurrentUser, db: DB) -> list[s.PrivacyRequestOut]:
    return requests.listing(db, who)


@router.post("/privacy/people/{user_id}/requests", status_code=201, dependencies=ANSWER)
def ask_for(user_id: uuid.UUID, body: s.PrivacyAsk, who: CurrentUser, db: DB) -> Made:
    return Made(id=requests.ask_for(db, who, user_id, body))


@router.post("/privacy/requests/{request_id}/answer", status_code=204, dependencies=ANSWER)
def answer(request_id: uuid.UUID, body: s.PrivacyAnswer, who: CurrentUser, db: DB) -> None:
    requests.decide(db, who, request_id, body)


@router.post("/privacy/requests/{request_id}/link", dependencies=ANSWER)
def their_copy(request_id: uuid.UUID, who: CurrentUser, db: DB) -> s.PrivacyLink:
    return s.PrivacyLink(url=requests.link(db, who, request_id))


@router.get("/privacy/notices", dependencies=ANSWER)
def notices(db: DB) -> list[s.NoticeOut]:
    return consent.notices(db)


@router.post("/privacy/notices", status_code=204, dependencies=ANSWER)
def new_notice(body: s.NoticeNew, who: CurrentUser, db: DB) -> None:
    consent.publish(db, who, body)


@router.get("/privacy/minors", dependencies=ANSWER)
def minors(db: DB) -> list[s.MinorOut]:
    return consent.children(db)


@router.post("/privacy/minors/{user_id}/consent", dependencies=ANSWER)
def give_consent(user_id: uuid.UUID, body: s.ParentalConsent, who: CurrentUser, db: DB) -> CodeOut:
    return CodeOut(one_time_code=consent.give(db, who, user_id, body))


@router.delete("/privacy/minors/{user_id}/consent", status_code=204, dependencies=ANSWER)
def withdraw_consent(user_id: uuid.UUID, who: CurrentUser, db: DB) -> None:
    consent.withdraw(db, who, user_id)


@router.get("/privacy/holds", dependencies=HOLD)
def holds(db: DB) -> list[s.HoldOut]:
    return requests.holds(db)


@router.post("/privacy/holds", status_code=201, dependencies=HOLD)
def new_hold(body: s.HoldNew, who: CurrentUser, db: DB) -> Made:
    return Made(id=requests.hold(db, who, body))


@router.delete("/privacy/holds/{hold_id}", status_code=204, dependencies=HOLD)
def lift_hold(hold_id: uuid.UUID, who: CurrentUser, db: DB) -> None:
    requests.lift(db, who, hold_id)


@router.get("/privacy/retention", dependencies=KEEP)
def periods(who: CurrentUser, db: DB) -> s.RetentionOut:
    return retention.shown(db, who)


@router.put("/privacy/retention/{category}", status_code=204, dependencies=KEEP)
def change_period(category: s.Category, body: s.PeriodIn, who: CurrentUser, db: DB) -> None:
    retention.change(db, who, category, body)


@router.post("/privacy/purges", status_code=201, dependencies=KEEP)
def dry_run(body: s.PurgeNew, who: CurrentUser, db: DB) -> Made:
    return Made(id=retention.plan(db, who, body.category))


@router.post("/privacy/purges/{purge_id}/approve", status_code=204, dependencies=KEEP)
def approve(purge_id: uuid.UUID, who: CurrentUser, db: DB) -> None:
    retention.approve(db, who, purge_id)
