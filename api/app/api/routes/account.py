from __future__ import annotations

import uuid

from fastapi import APIRouter

from app.api.deps import CurrentUser, HomeDB, signed_in
from app.schemas import identity as s
from app.services import auth

router = APIRouter(prefix="/api/me", tags=["account"], dependencies=signed_in)


@router.get("")
def me(who: CurrentUser, db: HomeDB) -> s.MeOut:
    p = auth.profile(db, who)
    return s.MeOut(
        id=p.user.id,
        display_name=p.user.display_name,
        login_id=p.user.login_id,
        language=p.user.language,
        roles=p.user.roles,
        capabilities=sorted(who.caps),
        is_swift=who.is_swift,
        mfa_enrolled=p.mfa_enrolled,
        mfa_required=p.mfa_required,
        mfa_due_at=p.mfa_due_at,
        has_password=p.user.password_hash is not None,
        org=s.OrgOut.model_validate(p.home),
        working_in=who.working_in,
    )


@router.patch("", status_code=204)
def change_me(body: s.MeChange, who: CurrentUser, db: HomeDB) -> None:
    auth.set_language(db, who, body.language)


@router.post("/password", status_code=204)
def change_password(body: s.PasswordChange, who: CurrentUser, db: HomeDB) -> None:
    auth.change_password(db, who, body.current.get_secret_value(), body.new.get_secret_value())


@router.post("/reauth", status_code=204)
def reauth(body: s.Reauth, who: CurrentUser, db: HomeDB) -> None:
    auth.reauthenticate(db, who, body.password.get_secret_value(), body.code)


@router.post("/mfa")
def start_mfa(who: CurrentUser) -> s.ChallengeOut:
    return s.ChallengeOut(challenge=auth.start_own_enrolment(who))


@router.delete("/mfa", status_code=204)
def remove_mfa(who: CurrentUser, db: HomeDB) -> None:
    auth.remove_own_mfa(db, who)


@router.get("/sessions")
def sessions(who: CurrentUser, db: HomeDB) -> list[s.SessionOut]:
    out = [s.SessionOut.model_validate(r) for r in auth.sessions(db, who)]
    for item in out:
        item.current = item.id == who.session_id
    return out


@router.delete("/sessions/{session_id}", status_code=204)
def end_session(session_id: uuid.UUID, who: CurrentUser, db: HomeDB) -> None:
    auth.end_session(db, who, session_id)
