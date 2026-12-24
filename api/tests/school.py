"""A client organisation that teaches: its learning lead, learners and material, over HTTP."""

from __future__ import annotations

import io
import subprocess
import tempfile
import uuid
import zipfile
from functools import lru_cache
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx
from fastapi.testclient import TestClient

from app import content_main
from app.core.db import session_scope
from app.models import (
    AttemptFlag,
    CourseVersion,
    Enrolment,
    LaunchSession,
    StepAttempt,
)
from tests.conftest import Client, make_user
from tests.team import Team, ok, run_jobs

LESSON = {"kind": "lesson", "blocks": [{"type": "text", "text": "Wear gloves."}]}


def archive(files: dict[str, bytes | str]) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in files.items():
            z.writestr(name, data)
    return out.getvalue()


def scorm(*items: str, version: str = "1.2", extra: str = "", more: str = "") -> bytes:
    """A package with one page for each item."""
    pages = items or ("Only page",)
    new = version != "1.2"
    space = (
        "http://www.adlnet.org/xsd/adlcp_v1p3"
        if new
        else "http://www.adlnet.org/xsd/adlcp_rootv1p2"
    )
    kind = "scormType" if new else "scormtype"
    listed = "".join(
        f'<item identifier="i{n}" identifierref="r{n}"><title>{t}</title>{extra}</item>'
        for n, t in enumerate(pages)
    )
    resources = "".join(
        f'<resource identifier="r{n}" type="webcontent" adlcp:{kind}="sco" href="p{n}.html?n={n}"/>'
        for n in range(len(pages))
    )
    manifest = (
        f'<manifest identifier="m" xmlns="http://www.imsglobal.org/xsd/imscp_v1p1"'
        f' xmlns:adlcp="{space}" xmlns:imsss="http://www.imsglobal.org/xsd/imsss">'
        f"<metadata><schemaversion>{version}</schemaversion></metadata>"
        f'<organizations default="o"><organization identifier="o"><title>Pump safety</title>'
        f"{listed}{more}</organization></organizations><resources>{resources}</resources></manifest>"
    )
    html = {f"p{n}.html": f"<title>{t}</title><h1>{t}</h1>" for n, t in enumerate(pages)}
    return archive({"imsmanifest.xml": manifest, "media/clip.txt": "0123456789", **html})


def cmi5(move_on: str = "Passed", mastery: str = "0.8") -> bytes:
    return archive(
        {
            "cmi5.xml": '<courseStructure xmlns="https://w3id.org/xapi/profiles/cmi5/v1/CourseStructure.xsd">'
            '<course id="https://x.test/c"><title><langstring lang="en">Valves</langstring></title>'
            "</course>"
            f'<au id="https://x.test/au1" moveOn="{move_on}" masteryScore="{mastery}">'
            '<title><langstring lang="en">Valve basics</langstring></title>'
            "<url>index.html</url><launchParameters>mode=1</launchParameters></au></courseStructure>",
            "index.html": "<h1>Valves</h1>",
        }
    )


def tincan() -> bytes:
    return archive(
        {
            "tincan.xml": '<tincan xmlns="http://projecttincan.com/tincan.xsd"><activities>'
            '<activity id="https://x.test/t1" type="http://adlnet.gov/expapi/activities/course">'
            "<name>Ladders</name><launch lang='en'>go.html</launch></activity>"
            "</activities></tincan>",
            "go.html": "<h1>Ladders</h1>",
        }
    )


@lru_cache
def movie(size: str = "640x360", seconds: int = 13, sound: bool = True) -> bytes:
    with tempfile.TemporaryDirectory() as folder:
        out = Path(folder) / "v.mp4"
        audio = ["-f", "lavfi", "-i", f"sine=d={seconds}"] if sound else []
        subprocess.run(
            ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"testsrc=s={size}:d={seconds}:r=10",
             *audio, "-pix_fmt", "yuv420p", "-c:v", "libx264", "-preset", "ultrafast", str(out)],
            check=True,
        )  # fmt: skip
        return out.read_bytes()


def lesson(title: str = "Read this", **more: Any) -> dict[str, Any]:
    return {"title": title, "body": LESSON, **more}


class School(Team):
    """Everything a ``Team`` has, plus people who learn and teach."""

    def __getattr__(self, name: str) -> Client:
        if name == "lead":
            self.people["lead"] = self.reader(None, "learning_lead")
            self.__dict__["lead"] = self.people["lead"]
            return self.people["lead"]
        return super().__getattr__(name)

    def learner(self, **kw: object) -> Client:
        c = self.client()
        user = make_user(self.org, "worker", **kw)
        assert c.sign_in(user).status_code == 200
        c.user = user  # type: ignore[attr-defined]
        return c

    # ------------------------------------------------------------ courses

    def course(self, code: str = "", track: str = "general", **more: Any) -> dict[str, Any]:
        code = code or f"C-{uuid.uuid4().hex[:8]}".upper()
        body = {"code": code, "title": f"Course {code}", "language": "en", "track": track, **more}
        made: dict[str, Any] = ok(self.lead("POST", "/api/courses", json=body), 201)
        return made

    def save(self, course: dict[str, Any], *steps: dict[str, Any], **more: Any) -> dict[str, Any]:
        draft = course["draft"]
        body = {
            "title": draft["title"], "description": "", "language": "en",
            "ordered": draft["ordered"], "steps": list(steps), "row_version": draft["row_version"],
            **more,
        }  # fmt: skip
        out: dict[str, Any] = ok(self.lead("PUT", f"/api/course-versions/{draft['id']}", json=body))
        return out

    def publish_course(self, course: dict[str, Any]) -> dict[str, Any]:
        draft = course["draft"]
        out: dict[str, Any] = ok(
            self.lead(
                "POST", f"/api/course-versions/{draft['id']}/publish",
                json={"row_version": draft["row_version"]},
            )
        )  # fmt: skip
        return out

    def live(self, *steps: dict[str, Any], **more: Any) -> dict[str, Any]:
        return self.publish_course(self.save(self.course(), *(steps or (lesson(),)), **more))

    def settings(self, course: dict[str, Any], **change: Any) -> httpx.Response:
        course = ok(self.lead("GET", f"/api/courses/{course['id']}"))
        keep = ("track", "visibility", "requires", "group_ids", "row_version")
        return self.lead(
            "PUT", f"/api/courses/{course['id']}", json={k: course[k] for k in keep} | change
        )

    def enrol(self, course: dict[str, Any], *who: Client, start: bool = True, **more: Any) -> None:
        ids = [str(w.user.id) for w in who]  # type: ignore[attr-defined]
        ok(self.lead("POST", f"/api/courses/{course['id']}/people", json={"user_ids": ids, **more}))
        for w in who if start else ():
            ok(w("POST", f"/api/learn/courses/{course['id']}/start"), 204)

    def seen(self, who: Client, course: dict[str, Any]) -> dict[str, Any]:
        out: dict[str, Any] = ok(who("GET", f"/api/learn/courses/{course['id']}"))
        return out

    def step(self, who: Client, course: dict[str, Any], index: int = 0) -> str:
        found = self.seen(who, course)["content"][index]
        return f"/api/learn/courses/{course['id']}/steps/{found['id']}"

    def bank(self, *questions: dict[str, Any]) -> str:
        body = {"title": "Bank", "language": "en", "questions": list(questions)}
        return str(ok(self.lead("POST", "/api/question-banks", json=body), 201)["id"])

    def group(self, name: str, learners: list[Client], teachers: list[Client] = []) -> str:  # noqa: B006
        body = {
            "name": name,
            "member_ids": [str(w.user.id) for w in learners],  # type: ignore[attr-defined]
            "teacher_ids": [str(w.user.id) for w in teachers],  # type: ignore[attr-defined]
        }
        return str(ok(self.lead("POST", "/api/groups", json=body), 201)["id"])

    # ------------------------------------------------------------ packages and video

    def package(self, data: bytes) -> dict[str, Any]:
        upload = self.upload(self.lead, "package", "course.zip", data)
        made = ok(
            self.lead("POST", "/api/courseware", json={"upload_id": upload, "title": "Pack"}), 201
        )
        run_jobs(self.org)
        rows = ok(self.lead("GET", "/api/courseware"))
        out: dict[str, Any] = next(r for r in rows if r["id"] == made["id"])
        return out

    def packaged(self, data: bytes, **more: Any) -> dict[str, Any]:
        ware = self.package(data)
        assert ware["status"] == "ready", ware
        return self.live(
            {"title": "Package", "body": {"kind": "package"}, "courseware_id": ware["id"], **more}
        )

    def video(self, data: bytes, **more: Any) -> dict[str, Any]:
        upload = self.upload(self.lead, "video", "clip.mp4", data)
        body = {"upload_id": upload, "title": "Clip", **more}
        made = ok(self.lead("POST", "/api/videos", json=body), 201)
        run_jobs(self.org)
        rows = ok(self.lead("GET", "/api/videos"))
        out: dict[str, Any] = next(r for r in rows if r["id"] == made["id"])
        return out

    def launch(self, who: Client, course: dict[str, Any], *, fresh: bool = False) -> Opened:
        path = f"{self.step(who, course)}/launch"
        return Opened(ok(who("POST", path, json={"fresh": fresh}), 201))

    # ------------------------------------------------------------ looking inside

    def flags(self) -> list[str]:
        with session_scope(self.org) as db:
            return sorted(code for (code,) in db.query(AttemptFlag.code))

    def age(self, minutes: float) -> None:
        """Pretend that every attempt and launch began earlier."""
        from datetime import timedelta

        with session_scope(self.org) as db:
            for a in db.query(StepAttempt):
                a.started_at -= timedelta(minutes=minutes)
            for x in db.query(LaunchSession):
                if x.opened_at:
                    x.opened_at -= timedelta(minutes=minutes)


class Opened:
    """A browser frame with an open package, on the package's own host name."""

    def __init__(self, launch: dict[str, Any], *, enter: bool = True) -> None:
        self.id, self.url = launch["id"], launch["url"]
        parts = urlsplit(self.url)
        self.origin = f"{parts.scheme}://{parts.netloc}"
        self.code = parse_qs(parts.query)["code"][0]
        self.http = TestClient(
            gateway(), base_url=self.origin, raise_server_exceptions=False, follow_redirects=False
        )
        self.seq = 0
        if enter:
            self.entered = self.http.get("/launch", params={"code": self.code})
            assert self.entered.status_code == 303, self.entered.text

    def data(self) -> dict[str, Any]:
        out: dict[str, Any] = ok(self.http.get("/player/data"))
        return out

    def commit(
        self, values: dict[str, str], item: int = 0, seq: int | None = None
    ) -> httpx.Response:
        self.seq = seq if seq is not None else self.seq + 1
        return self.http.post(
            "/player/commit",
            json={"item": item, "seq": self.seq, "values": values},
            headers={"Origin": self.origin},
        )

    def state(self, verb: str, item: int = 0, thing: str = "", **result: Any) -> httpx.Response:
        body = {
            "actor": {}, "verb": {"id": f"http://adlnet.gov/expapi/verbs/{verb}"},
            "object": {"id": thing or "https://x.test/au1"}, "result": result,
        }  # fmt: skip
        return self.http.post(
            f"/xapi/{item}/statements", json=body, headers={"Origin": self.origin}
        )


@lru_cache
def gateway() -> Any:
    return content_main.create_app()


def versions_of(org: str, course_id: str) -> list[CourseVersion]:
    with session_scope(org) as db:
        return list(db.query(CourseVersion).filter(CourseVersion.course_id == course_id))


def enrolments_of(org: str) -> list[Enrolment]:
    with session_scope(org) as db:
        rows = list(db.query(Enrolment))
        for r in rows:
            db.expunge(r)
        return rows
