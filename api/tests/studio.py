"""A client project, with the Swift team that makes it and the client who reviews it."""

from __future__ import annotations

import io
from typing import Any, ClassVar

import psycopg
from PIL import Image

from tests.conftest import DB, SUPER, Client
from tests.team import Team, ok, run_jobs

ANSWERS: dict[str, Any] = {
    "title": "Forklift safety", "goal": "Fewer incidents at the loading dock",
    "audience": "Dock operators", "devices": ["phone"], "languages": ["en", "hi"],
    "format": "course", "tool": "platform", "deliverables": [{"title": "Module 1"}],
    "launch_on": "2031-01-10", "timezone": "Asia/Kolkata", "workdays": [1, 2, 3, 4, 5],
    "day_starts": "09:00", "day_ends": "18:00", "holidays": ["2030-01-26"],
}  # fmt: skip
SCENE = {"title": "Welcome", "screen": "Welcome to the dock", "narration": "Hello."}


def pdf(pages: int = 2) -> bytes:
    out = io.BytesIO()
    first, *rest = (Image.new("RGB", (640, 360), (20 * n, 90, 120)) for n in range(1, pages + 1))
    first.save(out, "PDF", save_all=True, append_images=rest)
    return out.getvalue()


def sql(statement: str, *values: object) -> Any:
    with psycopg.connect(f"{SUPER}/{DB}", autocommit=True) as c:
        cur = c.execute(statement, values)  # type: ignore[arg-type]
        return cur.fetchall() if cur.description else None


class Studio(Team):
    PEOPLE: ClassVar[dict[str, tuple[tuple[str, ...], tuple[str, ...]]]] = {
        **Team.PEOPLE,
        "pm": (("project_manager",), ()),
        "qa": (("qa_reviewer",), ()),
        "qa2": (("qa_reviewer", "instructional_designer"), ()),
    }

    def __getattr__(self, name: str) -> Client:
        if name in ("reviewer", "reviewer2"):
            if name not in self.people:
                self.people[name] = self.reader(None, "client_reviewer")
            return self.people[name]
        return super().__getattr__(name)

    def project(self, *, held: bool = False, **answers: Any) -> dict[str, Any]:
        """``held``: the start gate stays closed until the client signed and ordered."""
        brief = ok(self.pm("POST", "/api/briefs"), 201)["id"]
        body = {"answers": {**ANSWERS, **answers}, "row_version": 1}
        saved = ok(self.pm("PUT", f"/api/briefs/{brief}", json=body))
        assert saved["missing"] == []
        path = f"/api/briefs/{brief}/project?row_version={saved['row_version']}"
        made = ok(self.pm("POST", path), 201)["id"]
        if not held:
            sql(
                "UPDATE core.projects SET waived_at = now(),"
                " waived_by_ref = gen_random_uuid()::text,"
                " waived_reason = 'Not what this test is about' WHERE id = %s",
                made,
            )
        return self.look(made)

    def look(self, project_id: str) -> dict[str, Any]:
        out: dict[str, Any] = ok(self.pm("GET", f"/api/projects/{project_id}"))
        return out

    def item(self, project: dict[str, Any], index: int = 0) -> dict[str, Any]:
        out: dict[str, Any] = self.look(project["id"])["deliverables"][index]
        return out

    def do_tasks(self, item: dict[str, Any]) -> None:
        for t in item["tasks"]:
            if t["stage_id"] == item["stage_id"]:
                ok(
                    self.author("PUT", f"/api/project-tasks/{t['id']}/done", json={"done": True}),
                    204,
                )

    def try_move(self, project: dict[str, Any], stage: str, note: str = "") -> Any:
        now = self.look(project["id"])
        item = now["deliverables"][0]
        target = next(x["id"] for x in now["stages"] if x["title"] == stage)
        body = {"stage_id": target, "note": note, "row_version": item["row_version"]}
        return self.pm("POST", f"/api/deliverables/{item['id']}/move", json=body)

    def forward(self, project: dict[str, Any], until: str) -> None:
        """Honestly through every stage: tasks done, and signed off where a gate asks for it."""
        while True:
            now = self.look(project["id"])
            item = now["deliverables"][0]
            at = next(i for i, x in enumerate(now["stages"]) if x["id"] == item["stage_id"])
            if now["stages"][at]["title"] == until:
                return
            self.do_tasks(item)
            if now["stages"][at]["gate"] == "client":
                build = self.storyboard(item["id"])
                self.decide(build)
            elif now["stages"][at]["gate"] == "release":
                self.release(self.item(project)["build_id"])
            ok(self.try_move(project, now["stages"][at + 1]["title"]), 204)

    def build(self, item_id: str, who: Client | None = None, **body: Any) -> str:
        path = f"/api/deliverables/{item_id}/builds"
        made = ok((who or self.author)("POST", path, json=body), 201)
        run_jobs(self.org)
        return str(made["id"])

    def storyboard(self, item_id: str, text: str = "Welcome") -> str:
        build = self.build(item_id, kind="storyboard", scenes=[{**SCENE, "screen": text}])
        ok(self.pm("POST", f"/api/builds/{build}/share"), 204)
        return build

    def decide(self, build: str, decision: str = "approved", note: str = "") -> None:
        body = {"decision": decision, "note": note}
        ok(self.reviewer("POST", f"/api/client/builds/{build}/decision", json=body), 204)

    def fill_checks(self, build: str) -> None:
        for c in ok(self.qa("GET", f"/api/builds/{build}/release"))["checks"]:
            if not c["automatic"]:
                body = {"state": "pass", "evidence": "Looked at it on a phone"}
                ok(self.qa("PUT", f"/api/builds/{build}/release/{c['code']}", json=body), 204)

    def release(self, build: str) -> None:
        self.fill_checks(build)
        ok(self.qa("POST", f"/api/builds/{build}/release", json={"decision": "approved"}), 204)
