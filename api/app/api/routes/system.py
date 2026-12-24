from __future__ import annotations

from fastapi import APIRouter, Response

from app.api.deps import public
from app.schemas import identity as s
from app.services import health

router = APIRouter(prefix="/api/health", tags=["system"])


@router.get("/live", dependencies=public("Load balancer probe"))
def live() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/ready", dependencies=public("Load balancer probe; names no hosts or versions"))
def ready(response: Response) -> s.Ready:
    checks = health.checks()
    # The API can serve without the worker, so a dead worker alerts but does not take it out.
    ok = checks["database"] and checks["storage"]
    response.status_code = 200 if ok else 503
    return s.Ready(ready=ok, checks=checks)
