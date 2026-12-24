"""The portfolio console and usage statements. Swift staff only, from their own organisation."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Query, Response

from app.api.deps import DB, CurrentUser, needs
from app.core.capabilities import Cap
from app.schemas import portfolio as s
from app.services import portfolio

router = APIRouter(prefix="/api/portfolio", tags=["portfolio"])
USAGE = needs(Cap.USAGE_VIEW, home_only=True)


@router.get("", dependencies=needs(Cap.PORTFOLIO_VIEW, home_only=True))
def portfolio_clients(who: CurrentUser, db: DB) -> list[s.PortfolioClient]:
    return portfolio.clients(db, who)


@router.get("/usage", dependencies=USAGE)
def portfolio_usage(
    who: CurrentUser, db: DB, month: Annotated[str, Query(pattern=s.MONTH)]
) -> s.Statement:
    return portfolio.statement(db, who, month)


@router.post("/statement", dependencies=USAGE, response_class=Response)
def make_statement(body: s.StatementAsk, who: CurrentUser, db: DB) -> Response:
    content, kind = portfolio.export(db, who, body)
    name = f"usage-{body.client or 'all'}-{body.month}.{body.kind}"
    return Response(
        content, media_type=kind, headers={"Content-Disposition": f'attachment; filename="{name}"'}
    )


@router.put("/limits", status_code=204, dependencies=needs(Cap.ORG_MANAGE, home_only=True))
def set_limit(body: s.LimitIn, who: CurrentUser, db: DB) -> None:
    portfolio.set_limit(db, who, body)
