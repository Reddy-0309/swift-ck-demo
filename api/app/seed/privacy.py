"""A demo for the privacy centre: the text for parents, two people under 18 and an open request.

The people are fictional. The text for parents is a sample and was not read by a lawyer.
"""

from __future__ import annotations

from app.core.db import TenantSession
from app.repositories import identity
from app.repositories import privacy as repo
from app.schemas import privacy as s
from app.seed.knowledge import as_principal
from app.services import users
from app.services.privacy import consent, requests

NOTICE = """Sample text for the demo. A lawyer has not read it.

Your child will take safety training at work. We keep their name, their courses and their results.
We do not record which guides they read, and they are on no list that compares people.

You can take this consent back at any time. Ask the training office. The account then closes."""


def load(db: TenantSession) -> None:
    if db.tenant_id != "retail" or repo.notices(db):
        return
    found = [identity.user_by_login(db, login) for login in ("client.admin", "worker.hi")]
    admin, worker = (as_principal(u, db.tenant_id, db.tenant_id) for u in found if u)
    consent.publish(db, admin, s.NoticeNew(language="en", text=NOTICE))
    for login, name in (("young.asha", "Asha (demo)"), ("young.dev", "Dev (demo)")):
        user, _ = users.create(
            db, None,
            users.NewUser(login_id=login, display_name=name, roles=["worker"], is_minor=True),
            source="demo",
        )  # fmt: skip
        if login == "young.asha":
            agreed = s.ParentalConsent(version=1, method="signed_form", evidence="Form 1 (demo)")
            consent.give(db, admin, user.id, agreed)
    ask = s.PrivacyAsk(kind="correction", note="My department is Billing, not Store.")
    requests.ask(db, worker, ask)
