"""A client organisation with the Swift people who work on its guides, driven over HTTP."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from typing import Any, ClassVar

import httpx
import psycopg

from app.core.db import session_scope
from app.jobs import tasks
from app.models import UserLanguage
from tests.conftest import DB, SUPER, Client, assign, make_org, make_user

MANUAL = """# Pump restart
1. Close valve V-12.
2. Wait 5 minutes.
Warning: Hot surface above 60 °C.
Never bypass the interlock.
Contact your supervisor if the pressure does not drop.
"""
#: Only everyday steps, so it may be LOW.
SIMPLE = """# Shift handover
1. Fill in the log sheet LG-3.
2. Greet the next team.
"""
HINDI = {
    "Pump restart": "पंप फिर चालू करना",
    "Close valve V-12.": "वाल्व V-12 बंद करें।",
    "Wait 5 minutes.": "5 मिनट रुकें।",
    "Hot surface above 60 °C.": "सतह 60 °C से अधिक गर्म है।",
    "Never bypass the interlock.": "इंटरलॉक को कभी बायपास न करें।",
    "Contact your supervisor if the pressure does not drop.": "दबाव कम न हो तो सुपरवाइज़र को बताएँ।",
    "Shift handover": "शिफ़्ट सौंपना",
    "Fill in the log sheet LG-3.": "लॉग शीट LG-3 भरें।",
    "Greet the next team.": "अगली टीम का स्वागत करें।",
}


def run_jobs(org: str) -> list[str]:
    """Do what the worker would, in order, until nothing is left."""
    done = []
    while True:
        with psycopg.connect(f"{SUPER}/{DB}", autocommit=True) as c:
            row = c.execute(
                "DELETE FROM procrastinate_jobs WHERE id = (SELECT min(id) FROM procrastinate_jobs"
                " WHERE args->>'tenant_id' = %s) RETURNING task_name, args",
                (org,),
            ).fetchone()
        if row is None:
            return done
        tasks.app.tasks[row[0]].func(**row[1])
        done.append(row[0])


def ok(r: httpx.Response, status: int = 200) -> Any:
    assert r.status_code == status, r.text
    return r.json() if r.content else None


def code(r: httpx.Response) -> tuple[int, str]:
    return r.status_code, r.json().get("code")


class Team:
    """Everyone is signed in and works in the client's organisation."""

    PEOPLE: ClassVar[dict[str, tuple[tuple[str, ...], tuple[str, ...]]]] = {
        "author": (("instructional_designer",), ()),
        "author2": (("instructional_designer",), ()),
        "sme": (("sme",), ()),
        "sme2": (("sme",), ("en", "hi")),
        "hazard": (("hazard_reviewer",), ("en", "hi", "ar")),
        "hazard_kn": (("hazard_reviewer",), ("kn",)),
        "bilingual": (("bilingual_reviewer",), ("hi", "ar")),
        "bilingual_kn": (("bilingual_reviewer",), ("kn",)),
        "media": (("media_producer",), ()),
    }

    def __init__(self, client: Callable[[], Client]) -> None:
        self.client, self.org = client, make_org()
        self.people: dict[str, Client] = {}

    def __getattr__(self, name: str) -> Client:
        if name not in self.PEOPLE and name != "worker":
            raise AttributeError(name)
        if name not in self.people:
            if name == "worker":
                self.people[name] = self.reader("operator")
            else:
                roles, languages = self.PEOPLE[name]
                self.people[name] = self.staff(roles, languages)
        return self.people[name]

    def staff(self, roles: tuple[str, ...], languages: tuple[str, ...] = ()) -> Client:
        user = make_user("swift", *roles, display_name=f"Demo {roles[0]}")
        with session_scope("swift") as db:
            db.add_all(
                UserLanguage(tenant_id="swift", user_id=user.id, language=x) for x in languages
            )
        assign(user, self.org)
        c = self.client()
        assert c.sign_in(user).status_code == 200
        ok(c("POST", f"/api/orgs/{self.org}/enter"))
        c.org = self.org
        return c

    def reader(self, work_role: str | None, *roles: str) -> Client:
        c = self.client()
        user = make_user(self.org, *roles, work_role=work_role)
        assert c.sign_in(user).status_code == 200
        c.user = user  # type: ignore[attr-defined]
        return c

    # ------------------------------------------------------------ files

    def upload(self, who: Client, kind: str, filename: str, data: bytes) -> str:
        """Start, send straight to storage, finish, check."""
        digest = hashlib.sha256(data).hexdigest()
        body = {"kind": kind, "filename": filename, "size": len(data), "sha256": digest}
        started = ok(who("POST", "/api/uploads", json=body), 201)
        sent = httpx.put(started["urls"][0], content=data)
        assert sent.status_code == 200, sent.text
        path = f"/api/uploads/{started['upload']['id']}"
        ok(who("POST", f"{path}/complete", json={"etags": [sent.headers["etag"]]}))
        run_jobs(self.org)
        assert ok(who("GET", path))["status"] == "ready"
        return str(started["upload"]["id"])

    def source(self, text: str = MANUAL, key: str = "SOP-1", language: str = "en") -> str:
        upload = self.upload(self.author, "document", "manual.md", text.encode())
        body = {"upload_id": upload, "title": "Manual", "language": language, "document_key": key}
        made = ok(self.author("POST", "/api/sources", json=body), 201)
        run_jobs(self.org)
        return str(made["id"])

    # ------------------------------------------------------------ guides

    def draft(self, text: str = MANUAL, key: str = "SOP-1") -> dict[str, Any]:
        source = self.source(text, key)
        ok(self.author("POST", f"/api/sources/{source}/draft", json={}), 202)
        run_jobs(self.org)
        row = next(
            g for g in ok(self.author("GET", "/api/guides")) if g["key"].startswith(key.lower())
        )
        return self.version(row["latest"]["id"])

    def version(self, version_id: str, who: Client | None = None) -> dict[str, Any]:
        out: dict[str, Any] = ok((who or self.author)("GET", f"/api/versions/{version_id}"))
        return out

    def post(self, who: Client, v: dict[str, Any], action: str, **body: Any) -> httpx.Response:
        return who("POST", f"/api/versions/{v['id']}/{action}", json=body)

    def submit(self, v: dict[str, Any], *, minor: bool = False) -> dict[str, Any]:
        v = self.version(v["id"])
        out: dict[str, Any] = ok(
            self.post(self.author, v, "submit", row_version=v["row_version"], minor=minor)
        )
        return out

    def approve(self, v: dict[str, Any], *who: Client, **more: Any) -> dict[str, Any]:
        for person in who:
            v = ok(
                self.post(
                    person, v, "decision", content_hash=v["content_hash"], approve=True, **more
                )
            )
        return v

    def publish(
        self, v: dict[str, Any] | None = None, *, minor: bool = False, **more: Any
    ) -> dict[str, Any]:
        """All the way from a draft, with every approval it needs."""
        v = self.submit(v or self.draft(), minor=minor)
        v = self.approve(v, self.sme, confirm_minor=minor)
        if v["next_role"] == "hazard":
            v = self.approve(v, self.hazard)
        out: dict[str, Any] = ok(
            self.post(self.sme, v, "publish", content_hash=v["content_hash"], **more)
        )
        assert out["state"] == "published"
        return out

    def edited(self, v: dict[str, Any], change: Callable[[dict[str, Any]], None]) -> dict[str, Any]:
        """Save the draft after ``change`` has altered its body."""
        body = body_of(v)
        change(body)
        out: dict[str, Any] = ok(self.author("PUT", f"/api/versions/{v['id']}", json=body))
        return out

    def next_version(
        self, v: dict[str, Any], change: Callable[[dict[str, Any]], None] = lambda _: None
    ) -> dict[str, Any]:
        made = ok(self.author("POST", f"/api/guides/{v['guide_id']}/versions"), 201)
        return self.edited(made, change)

    # ------------------------------------------------------------ translations

    def translate(
        self, v: dict[str, Any], language: str = "hi", words: dict[str, str] = HINDI
    ) -> dict[str, Any]:
        path = f"/api/versions/{v['id']}/translations"
        t = ok(self.author2("POST", path, json={"language": language}), 201)
        return self.save_translation(t, words)

    def save_translation(self, t: dict[str, Any], words: dict[str, str]) -> dict[str, Any]:
        body = {
            "row_version": t["row_version"],
            "title": words[t["version"]["title"]],
            "blocks": {b["key"]: words[b["source"]] for b in t["blocks"]},
        }
        out: dict[str, Any] = ok(self.author2("PUT", f"/api/translations/{t['id']}", json=body))
        return out

    def tr(self, who: Client, t: dict[str, Any], action: str, **body: Any) -> httpx.Response:
        return who("POST", f"/api/translations/{t['id']}/{action}", json=body)

    def approve_translation(self, t: dict[str, Any], *who: Client) -> dict[str, Any]:
        """Submit, then the bilingual and, when needed, the hazard reviewer."""
        t = ok(self.tr(self.author2, t, "submit", row_version=t["row_version"]))
        for person in who or (self.bilingual, self.hazard):
            if t["state"] == "approved":
                break
            t = ok(self.tr(person, t, "decision", content_hash=t["content_hash"], approve=True))
        assert t["state"] == "approved"
        return t

    # ------------------------------------------------------------ reading

    def read(self, key: str, who: Client | None = None, language: str = "en") -> dict[str, Any]:
        out: dict[str, Any] = ok(
            (who or self.worker)("GET", f"/api/knowledge/guides/{key}?language={language}")
        )
        return out


FIELDS = (
    "title", "escalation_route", "audience", "task_ids", "situation_codes", "equipment_models",
    "asset_ids", "zone_ids", "workflow_states", "screen_ids",
)  # fmt: skip


def body_of(v: dict[str, Any]) -> dict[str, Any]:
    """What the editor sends back for an unchanged version."""
    return {
        "row_version": v["row_version"],
        **{f: v[f] for f in FIELDS},
        "blocks": [
            {"key": b["key"], "type": b["type"], "text": b["text"],
             "uncited_reason": b["uncited_reason"]}
            for b in v["blocks"]
        ],
    }  # fmt: skip


def audit_of(org: str, action: str) -> list[dict[str, Any]]:
    with psycopg.connect(f"{SUPER}/{DB}") as c:
        rows = c.execute(
            "SELECT details::text FROM core.audit_entries WHERE tenant_id = %s AND action = %s"
            " ORDER BY seq",
            (org, action),
        ).fetchall()
    return [json.loads(r[0]) for r in rows]
