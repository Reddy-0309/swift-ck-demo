"""Swift Studio. Staff and clients have separate endpoints, so that nothing internal leaks."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Query

from app.api.deps import DB, CurrentUser, needs
from app.core.capabilities import Cap
from app.schemas import studio as s
from app.schemas.knowledge import RowVersion
from app.schemas.learn import LaunchOut, Made, PlayOut
from app.services.studio import builds, changes, clients, projects, release, start, tasks

router = APIRouter(prefix="/api", tags=["studio"])
#: Roles with these exist only in Swift (``core.capabilities``).
#: An administrator reads a project to decide whether it may start without its papers.
READ = needs(
    Cap.PROJECT_MANAGE, Cap.STORYBOARD_EDIT, Cap.QA_SIGNOFF, Cap.MEDIA_PRODUCE, Cap.START_WAIVE
)
TEAM = needs(Cap.PROJECT_MANAGE, Cap.STORYBOARD_EDIT, Cap.QA_SIGNOFF, Cap.MEDIA_PRODUCE)
MANAGE = needs(Cap.PROJECT_MANAGE)
PLAN = needs(Cap.MILESTONE_MANAGE)
MAKE = needs(Cap.STORYBOARD_EDIT, Cap.MEDIA_PRODUCE, Cap.PROJECT_MANAGE)
SHARE = needs(Cap.REVIEW_MODERATE)
QA = needs(Cap.QA_SIGNOFF)
CHANGES = needs(Cap.CHANGE_REQUEST_MANAGE)
CLIENT = needs(Cap.REVIEW_COMMENT)
DECIDE = needs(Cap.MILESTONE_SIGNOFF)
#: Who makes the course or guide also says which deliverable it is.
LINK = needs(Cap.PROJECT_MANAGE, Cap.STORYBOARD_EDIT)
#: The service shows a client only shared builds.
EITHER = needs(
    Cap.PROJECT_MANAGE, Cap.STORYBOARD_EDIT, Cap.QA_SIGNOFF, Cap.MEDIA_PRODUCE, Cap.REVIEW_COMMENT
)
Scene = Annotated[str | None, Query(max_length=64)]


# ---------------------------------------------------------------------------- the needs form


@router.get("/project-formats", dependencies=MANAGE)
def formats(who: CurrentUser) -> list[s.FormatOut]:
    return projects.formats()


@router.get("/briefs", dependencies=MANAGE)
def briefs(db: DB) -> list[s.BriefOut]:
    return projects.briefs(db)


@router.post("/briefs", status_code=201, dependencies=MANAGE)
def start_brief(who: CurrentUser, db: DB) -> Made:
    return Made(id=projects.start_brief(db, who))


@router.get("/briefs/{brief_id}", dependencies=MANAGE)
def brief(brief_id: uuid.UUID, db: DB) -> s.BriefOut:
    return projects.brief(db, brief_id)


@router.put("/briefs/{brief_id}", dependencies=MANAGE)
def save_brief(brief_id: uuid.UUID, body: s.BriefSave, db: DB) -> s.BriefOut:
    return projects.save_brief(db, brief_id, body)


@router.delete("/briefs/{brief_id}", status_code=204, dependencies=MANAGE)
def drop_brief(brief_id: uuid.UUID, db: DB) -> None:
    projects.drop_brief(db, brief_id)


@router.post("/briefs/{brief_id}/project", status_code=201, dependencies=MANAGE)
def create_project(
    brief_id: uuid.UUID, row_version: Annotated[RowVersion, Query()], who: CurrentUser, db: DB
) -> Made:
    return Made(id=projects.create(db, who, brief_id, row_version))


# ---------------------------------------------------------------------------- projects


@router.get("/projects", dependencies=READ)
def listing(db: DB) -> list[s.ProjectListed]:
    return projects.listing(db)


@router.get("/projects/{project_id}", dependencies=READ)
def project(project_id: uuid.UUID, who: CurrentUser, db: DB) -> s.ProjectOut:
    return projects.shown(db, who, project_id)


@router.put("/projects/{project_id}", status_code=204, dependencies=MANAGE)
def change_project(project_id: uuid.UUID, body: s.ProjectChange, who: CurrentUser, db: DB) -> None:
    projects.change(db, who, project_id, body)


@router.put("/projects/{project_id}/stages", status_code=204, dependencies=PLAN)
def set_stages(project_id: uuid.UUID, body: s.StagesIn, who: CurrentUser, db: DB) -> None:
    projects.set_stages(db, who, project_id, body)


@router.get("/project-orders", dependencies=MANAGE)
def project_orders(db: DB) -> list[s.StartOrder]:
    return start.orders_to_choose(db)


@router.put("/projects/{project_id}/order", status_code=204, dependencies=MANAGE)
def link_order(project_id: uuid.UUID, body: s.OrderLink, who: CurrentUser, db: DB) -> None:
    projects.link_order(db, who, project_id, body)


@router.post(
    "/projects/{project_id}/waive-start", status_code=204, dependencies=needs(Cap.START_WAIVE)
)
def waive_start(project_id: uuid.UUID, body: s.StartWaive, who: CurrentUser, db: DB) -> None:
    projects.waive_start(db, who, project_id, body)


@router.get("/projects/{project_id}/history", dependencies=READ)
def history(project_id: uuid.UUID, db: DB) -> list[s.EventOut]:
    return projects.history(db, project_id)


@router.post("/projects/{project_id}/deliverables", status_code=201, dependencies=MANAGE)
def add_deliverable(project_id: uuid.UUID, body: s.DeliverableIn, who: CurrentUser, db: DB) -> Made:
    return Made(id=projects.add_deliverable(db, who, project_id, body))


@router.put("/deliverables/{deliverable_id}", status_code=204, dependencies=LINK)
def change_deliverable(
    deliverable_id: uuid.UUID, body: s.DeliverableChange, who: CurrentUser, db: DB
) -> None:
    projects.change_deliverable(db, who, deliverable_id, body)


@router.post("/deliverables/{deliverable_id}/move", status_code=204, dependencies=PLAN)
def move(deliverable_id: uuid.UUID, body: s.Move, who: CurrentUser, db: DB) -> None:
    projects.move(db, who, deliverable_id, body)


@router.post("/deliverables/{deliverable_id}/tasks", status_code=201, dependencies=MANAGE)
def add_task(deliverable_id: uuid.UUID, body: s.TaskIn, who: CurrentUser, db: DB) -> Made:
    return Made(id=tasks.add(db, who, deliverable_id, body))


@router.put("/project-tasks/{task_id}", status_code=204, dependencies=MANAGE)
def change_task(task_id: uuid.UUID, body: s.TaskChange, who: CurrentUser, db: DB) -> None:
    tasks.change(db, who, task_id, body)


@router.put("/project-tasks/{task_id}/done", status_code=204, dependencies=TEAM)
def finish_task(task_id: uuid.UUID, body: s.Done, who: CurrentUser, db: DB) -> None:
    tasks.tick(db, who, task_id, body.done)


@router.post("/project-tasks/{task_id}/steps", status_code=204, dependencies=TEAM)
def step_task(task_id: uuid.UUID, body: s.TaskMove, who: CurrentUser, db: DB) -> None:
    tasks.step(db, who, task_id, body)


@router.get("/project-tasks", dependencies=TEAM)
def open_tasks(who: CurrentUser, db: DB) -> s.TasksOut:
    return tasks.listing(db, who)


@router.delete("/project-tasks/{task_id}", status_code=204, dependencies=MANAGE)
def drop_task(task_id: uuid.UUID, who: CurrentUser, db: DB) -> None:
    tasks.drop(db, who, task_id)


# ---------------------------------------------------------------------------- builds


@router.get("/deliverables/{deliverable_id}/builds", dependencies=TEAM)
def build_list(deliverable_id: uuid.UUID, db: DB) -> list[s.BuildListed]:
    return builds.listing(db, deliverable_id)


@router.post("/deliverables/{deliverable_id}/builds", status_code=201, dependencies=MAKE)
def add_build(deliverable_id: uuid.UUID, body: s.BuildNew, who: CurrentUser, db: DB) -> Made:
    return Made(id=builds.add(db, who, deliverable_id, body))


@router.get("/builds/{build_id}", dependencies=TEAM)
def build(build_id: uuid.UUID, who: CurrentUser, db: DB) -> s.StaffBuild:
    return builds.for_staff(db, who, build_id)


@router.post("/builds/{build_id}/share", status_code=204, dependencies=SHARE)
def share(build_id: uuid.UUID, who: CurrentUser, db: DB) -> None:
    builds.share(db, who, build_id)


@router.post("/builds/{build_id}/launch", status_code=201, dependencies=EITHER)
def launch(build_id: uuid.UUID, who: CurrentUser, db: DB, scene: Scene = None) -> LaunchOut:
    return builds.launch(db, who, build_id, scene)


@router.post("/builds/{build_id}/play", status_code=201, dependencies=EITHER)
def play(build_id: uuid.UUID, who: CurrentUser, db: DB, scene: Scene = None) -> PlayOut:
    return builds.play(db, who, build_id, scene)


@router.post("/builds/{build_id}/comments", status_code=201, dependencies=TEAM)
def comment(build_id: uuid.UUID, body: s.StaffPinNew, who: CurrentUser, db: DB) -> Made:
    return Made(id=builds.add_pin(db, who, build_id, body))


@router.post("/pins/{pin_id}/replies", status_code=201, dependencies=TEAM)
def reply(pin_id: uuid.UUID, body: s.StaffReplyNew, who: CurrentUser, db: DB) -> Made:
    return Made(id=builds.reply(db, who, pin_id, body))


@router.put("/pins/{pin_id}/state", status_code=204, dependencies=EITHER)
def comment_state(pin_id: uuid.UUID, body: s.PinState, who: CurrentUser, db: DB) -> None:
    builds.set_pin_state(db, who, pin_id, body)


@router.put("/pins/{pin_id}/owner", status_code=204, dependencies=TEAM)
def comment_owner(pin_id: uuid.UUID, body: s.PinOwner, who: CurrentUser, db: DB) -> None:
    builds.set_pin_owner(db, who, pin_id, body)


# ---------------------------------------------------------------------------- release


@router.get("/builds/{build_id}/release", dependencies=TEAM)
def checklist(build_id: uuid.UUID, who: CurrentUser, db: DB) -> s.ReleaseOut:
    return release.shown(db, who, build_id)


@router.put("/builds/{build_id}/release/{code}", status_code=204, dependencies=QA)
def check(build_id: uuid.UUID, code: str, body: s.ReleaseCheckIn, who: CurrentUser, db: DB) -> None:
    release.check(db, who, build_id, code, body)


@router.post("/builds/{build_id}/release", status_code=204, dependencies=QA)
def sign_release(build_id: uuid.UUID, body: s.Decision, who: CurrentUser, db: DB) -> None:
    release.sign(db, who, build_id, body)


# ---------------------------------------------------------------------------- change requests


@router.get("/projects/{project_id}/changes", dependencies=TEAM)
def change_list(project_id: uuid.UUID, db: DB) -> s.ChangesOut:
    return changes.listing(db, project_id)


@router.post("/projects/{project_id}/changes", status_code=201, dependencies=EITHER)
def ask(project_id: uuid.UUID, body: s.ChangeNew, who: CurrentUser, db: DB) -> Made:
    return Made(id=changes.ask(db, who, project_id, body))


@router.put("/changes/{change_id}/estimate", status_code=204, dependencies=CHANGES)
def estimate(change_id: uuid.UUID, body: s.Estimate, who: CurrentUser, db: DB) -> None:
    changes.estimate(db, who, change_id, body)


@router.put("/changes/{change_id}/decision", status_code=204, dependencies=DECIDE)
def decide_change(change_id: uuid.UUID, body: s.ChangeDecision, who: CurrentUser, db: DB) -> None:
    changes.decide(db, who, change_id, body)


@router.put("/changes/{change_id}/state", status_code=204, dependencies=CHANGES)
def step(change_id: uuid.UUID, body: s.ChangeStep, who: CurrentUser, db: DB) -> None:
    changes.step(db, who, change_id, body)


# ---------------------------------------------------------------------------- the client's side


@router.get("/client/builds", dependencies=CLIENT)
def waiting(db: DB) -> list[s.ReviewListed]:
    return builds.waiting(db)


@router.get("/client/projects", dependencies=CLIENT)
def client_projects(db: DB) -> list[s.ClientProject]:
    return clients.projects_of(db)


@router.get("/client/projects/{project_id}/changes", dependencies=CLIENT)
def client_changes(project_id: uuid.UUID, db: DB) -> s.ChangesOut:
    return clients.changes_of(db, project_id)


@router.get("/client/builds/{build_id}", dependencies=CLIENT)
def client_build(build_id: uuid.UUID, who: CurrentUser, db: DB) -> s.ClientBuild:
    return builds.for_client(db, who, build_id)


@router.post("/client/builds/{build_id}/comments", status_code=201, dependencies=CLIENT)
def client_comment(build_id: uuid.UUID, body: s.PinNew, who: CurrentUser, db: DB) -> Made:
    return Made(id=builds.add_pin(db, who, build_id, body))


@router.post("/client/pins/{pin_id}/replies", status_code=201, dependencies=CLIENT)
def client_reply(pin_id: uuid.UUID, body: s.ReplyNew, who: CurrentUser, db: DB) -> Made:
    return Made(id=builds.reply(db, who, pin_id, body))


@router.post("/client/builds/{build_id}/decision", status_code=204, dependencies=DECIDE)
def decide(build_id: uuid.UUID, body: s.Decision, who: CurrentUser, db: DB) -> None:
    builds.decide(db, who, build_id, body)
