"""Complaints: a public form, a person's own list, and the desk."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Query, Request

from app.api.deps import DB, CurrentUser, HomeDB, client_ip, needs, public, signed_in
from app.core.capabilities import Cap
from app.schemas import grievance as s
from app.services import grievance

router = APIRouter(prefix="/api", tags=["grievance"])
DESK = needs(Cap.PRIVACY_REQUEST, Cap.PRIVACY_MANAGE)
FORM = public("Anyone can complain without an account")
CODE = public("The code from the receipt is the proof")


@router.get("/complaints/officer", dependencies=public("The officer's name has to be public"))
def officer_name(request: Request, org: Annotated[str, Query(max_length=63)] = "") -> s.OfficerOut:
    return grievance.officer_name(org, client_ip(request))


@router.post("/complaints", status_code=201, dependencies=FORM)
def complain(body: s.PublicComplaint, request: Request) -> s.ComplaintFiled:
    return grievance.file_in_public(body, client_ip(request))


@router.post("/complaints/status", dependencies=CODE)
def complaint_status(body: s.ComplaintKey, request: Request) -> s.ComplaintOut:
    return grievance.status_in_public(body, client_ip(request))


@router.post("/complaints/reply", dependencies=CODE)
def complaint_reply(body: s.PublicReply, request: Request) -> s.ComplaintOut:
    return grievance.reply_in_public(body, client_ip(request))


@router.get("/me/complaints", dependencies=signed_in)
def my_complaints(who: CurrentUser, db: HomeDB) -> list[s.ComplaintOut]:
    return grievance.own(db, who)


@router.post("/me/complaints", status_code=201, dependencies=signed_in)
def complain_signed_in(body: s.ComplaintIn, who: CurrentUser, db: HomeDB) -> s.ComplaintFiled:
    return grievance.file_own(db, who, body)


@router.post("/me/complaints/{complaint_id}/reply", status_code=204, dependencies=signed_in)
def my_reply(complaint_id: uuid.UUID, body: s.ComplaintReply, who: CurrentUser, db: HomeDB) -> None:
    grievance.reply_own(db, who, complaint_id, body.text)


@router.get("/grievances", dependencies=DESK)
def grievance_list(who: CurrentUser, db: DB) -> list[s.GrievanceRow]:
    return grievance.listing(db, who)


@router.get("/grievances/officer", dependencies=DESK)
def officer(db: DB) -> s.OfficerSettings:
    return grievance.officer(db)


@router.put("/grievances/officer", status_code=204, dependencies=DESK)
def save_officer(body: s.OfficerIn, who: CurrentUser, db: DB) -> None:
    grievance.save_officer(db, who, body)


@router.get("/grievances/{grievance_id}", dependencies=DESK)
def grievance_detail(grievance_id: uuid.UUID, who: CurrentUser, db: DB) -> s.GrievanceOut:
    return grievance.detail(db, who, grievance_id)


@router.post("/grievances/{grievance_id}/answer", status_code=204, dependencies=DESK)
def answer(grievance_id: uuid.UUID, body: s.GrievanceAnswer, who: CurrentUser, db: DB) -> None:
    grievance.answer(db, who, grievance_id, body)


@router.post("/grievances/{grievance_id}/note", status_code=204, dependencies=DESK)
def note(grievance_id: uuid.UUID, body: s.ComplaintReply, who: CurrentUser, db: DB) -> None:
    grievance.note(db, who, grievance_id, body.text)


@router.post("/grievances/{grievance_id}/resolve", status_code=204, dependencies=DESK)
def resolve(grievance_id: uuid.UUID, body: s.GrievanceEnd, who: CurrentUser, db: DB) -> None:
    grievance.resolve(db, who, grievance_id, body)
