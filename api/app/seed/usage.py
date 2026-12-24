"""Ninety days of made-up usage for each demo client, and a plan for one of them."""

from __future__ import annotations

from datetime import timedelta

from app.core.db import TenantSession
from app.core.security import utcnow
from app.models import UsageLimit
from app.repositories import usage as repo

DAYS = 90
PLAN = {"seats": 25.0, "storage_gb": 5.0, "video_minutes": 400.0, "ai_credits": 500.0}


def load(db: TenantSession) -> None:
    today = utcnow().date()
    first = today - timedelta(days=DAYS)
    if repo.measured(db, first, "seats"):
        return
    seats, languages = repo.seats(db), repo.languages(db)
    for n in range(DAYS):
        day = first + timedelta(days=n)
        busy = 0.2 if day.weekday() == 6 else 1.0 + (n % 5) / 10
        repo.peak(db, day, "seats", max(1, seats - (DAYS - n) // 20))
        repo.peak(db, day, "languages", languages)
        repo.peak(db, day, "storage_gb", round(0.4 + n / 100, 2))
        repo.add(db, day, "video_minutes", round(22 * busy, 1))
        if n % 7 == 2:
            repo.add(db, day, "ai_credits", 38.5)
    if db.tenant_id == "logistics":
        for meter, included in PLAN.items():
            db.add(UsageLimit(tenant_id=db.tenant_id, meter=meter, included=included))
    db.flush()
