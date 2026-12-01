"""Two demonstration host applications that embed Swift knowledge.

* Tamarind core-banking help panel (bank)  — general help plus restricted guidance for branch managers.
* Nadu residence certificate e-form (egov) — live governed help beside each form section.

Each host keeps its API key and signing secret on the server. The browser only ever talks to this
host's own endpoints; the host signs a short-lived claim for the end user and calls Swift
server-to-server. Credentials come from HOST_<NAME>_KEY / HOST_<NAME>_SECRET, or are derived from
SCK_SEED_HOST_SECRET (the same value the Swift demo seed used).
"""

from __future__ import annotations

import hashlib
import hmac
import os
import time
import uuid
from pathlib import Path

import httpx
import jwt
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import HTMLResponse, JSONResponse, Response

SWIFT_API = os.environ.get("SWIFT_API_URL", "http://localhost:8000").rstrip("/")
CONTRACT = "0.1-demo"
PAGES = Path(__file__).parent / "pages"

HOSTS = {
    "bank": {
        "host_key": "core-banking-help",
        "tenant": "bank",
        "name": "Tamarind core-banking help panel",
        "users": {
            "farhan": {"label": "Farhan — Branch officer", "role": "branch_officer"},
            "bhavana": {"label": "Bhavana — Branch manager", "role": "branch_manager"},
        },
        "tasks": [
            ("T-CASH-OPEN", "Opening the cash counter"),
            ("T-KYC-CHECK", "Customer identity check"),
            ("T-SUSPICIOUS-TXN", "Suspicious transaction"),
        ],
    },
    "portal": {
        "host_key": "residence-form",
        "tenant": "egov",
        "name": "Nadu residence certificate e-form",
        "users": {
            "citizen": {"label": "Citizen applicant", "role": "applicant"},
            "officer": {
                "label": "Verification officer",
                "role": "verification_officer",
            },
        },
        "tasks": [
            ("T-FORM-APPLICANT", "Applicant details"),
            ("T-FORM-ADDRESS", "Proof of address"),
            ("T-VERIFY-INCOME", "Income-proof review"),
        ],
    },
}


def credentials(host: dict) -> tuple[str, str]:
    name = host["host_key"].upper().replace("-", "_")
    key, secret = (
        os.environ.get(f"HOST_{name}_KEY"),
        os.environ.get(f"HOST_{name}_SECRET"),
    )
    if key and secret:
        return key, secret
    seed = os.environ.get("SCK_SEED_HOST_SECRET")
    if not seed:
        raise HTTPException(503, "Host credentials are not configured")
    digest = hmac.new(
        seed.encode(), host["host_key"].encode(), hashlib.sha256
    ).hexdigest()
    signing = hmac.new(
        seed.encode(), f"signing:{host['host_key']}".encode(), hashlib.sha256
    )
    return f"sck_host_{digest[:8]}_{digest[8:56]}", signing.hexdigest()


def swift_headers(host: dict, subject: str, role: str) -> dict:
    key, secret = credentials(host)
    now = int(time.time())
    claim = jwt.encode(
        {
            "iss": host["host_key"],
            "sub": subject,
            "role": role,
            "iat": now,
            "exp": now + 120,
        },
        secret,
        algorithm="HS256",
    )
    return {"Authorization": f"Bearer {key}", "X-Host-Claim": claim}


app = FastAPI(title="Swift host demos", docs_url=None, redoc_url=None)


def _host(name: str) -> dict:
    if name not in HOSTS:
        raise HTTPException(404)
    return HOSTS[name]


@app.get("/healthz")
def healthz() -> dict:
    return {"status": "ok"}


@app.get("/favicon.ico", include_in_schema=False)
def favicon() -> Response:
    return Response(status_code=204)


@app.get("/{name}/config")
def config(name: str) -> dict:
    host = _host(name)
    return {
        "name": host["name"],
        "users": {k: v["label"] for k, v in host["users"].items()},
        "tasks": [{"id": i, "label": label} for i, label in host["tasks"]],
    }


@app.get("/{name}/help")
async def help_for(
    name: str,
    user: str = Query(...),
    task: str = Query(...),
    language: str = Query("en"),
) -> JSONResponse:
    host = _host(name)
    person = host["users"].get(user)
    if person is None:
        raise HTTPException(400, "Unknown demo user")
    body = {
        "contract_version": CONTRACT,
        "tenant_id": host["tenant"],
        "request_id": uuid.uuid4().hex,
        "language": language,
        "task_id": task,
        "host_app_id": host["host_key"],
        "host_version": "1.0.0",
    }
    async with httpx.AsyncClient(timeout=20) as client:
        r = await client.post(
            f"{SWIFT_API}/api/host/knowledge",
            json=body,
            headers=swift_headers(host, f"{name}-{user}", person["role"]),
        )
    if r.status_code >= 400:
        raise HTTPException(r.status_code, r.text[:300])
    return JSONResponse(r.json())


@app.get("/", response_class=HTMLResponse)
def index() -> str:
    return (PAGES / "index.html").read_text()


@app.get("/{name}", response_class=HTMLResponse)
def page(name: str) -> str:
    _host(name)
    return (PAGES / f"{name}.html").read_text()
