"""A demo for the complaints desk: a new complaint and an answered one. Fictional people."""

from __future__ import annotations

from app.core.db import TenantSession
from app.repositories import grievance as repo
from app.repositories import identity
from app.schemas import grievance as s
from app.seed.knowledge import as_principal
from app.services import grievance


def load(db: TenantSession) -> None:
    if db.tenant_id != "retail" or repo.officer(db):
        return
    found = [identity.user_by_login(db, x) for x in ("client.admin", "worker.hi", "worker.kn")]
    admin, first, second = (as_principal(u, db.tenant_id, db.tenant_id) for u in found if u)
    who = s.OfficerIn(name="Meera (demo officer)", email="officer@retail.example", row_version=0)
    grievance.save_officer(db, admin, who)
    body = s.ComplaintIn(topic="access", text="The text is too small on the phone in our store.")
    grievance.file_own(db, first, body)
    grievance.answer(
        db, admin, repo.listed(db, first.user_id)[0].id,
        s.GrievanceAnswer(text="Which phone do you use? We want to try it.", waiting=True),
    )  # fmt: skip
    text = "The returns guide says 7 days, but the poster says 10."
    grievance.file_own(db, second, s.ComplaintIn(topic="wrong_guidance", text=text))
