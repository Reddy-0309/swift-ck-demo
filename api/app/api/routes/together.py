"""Messages, meetings, dependencies, files, hours and lessons of a project. The client has its own
addresses, which answer only with what is meant for the client."""

from __future__ import annotations

import uuid
from datetime import datetime

from fastapi import APIRouter, Response

from app.api.deps import DB, CurrentUser, needs
from app.core.capabilities import Cap
from app.schemas import together as s
from app.schemas.knowledge import RowVersion
from app.schemas.learn import Made
from app.schemas.lifecycle import FileLink
from app.services.studio import attachments, hours, lessons, messages, tasks

router = APIRouter(prefix="/api", tags=["together"])
TEAM = needs(Cap.PROJECT_MANAGE, Cap.STORYBOARD_EDIT, Cap.QA_SIGNOFF, Cap.MEDIA_PRODUCE)
MANAGE = needs(Cap.PROJECT_MANAGE)
CHECK = needs(Cap.PROJECT_MANAGE, Cap.QA_SIGNOFF)
CLIENT = needs(Cap.REVIEW_COMMENT)

# ---------------------------------------------------------------------------- messages


@router.get("/projects/{project_id}/messages", dependencies=TEAM)
def project_messages(
    project_id: uuid.UUID, who: CurrentUser, db: DB, audience: s.Audience = "team",
    before: datetime | None = None,
) -> s.ProjectMessages:  # fmt: skip
    return messages.listing(db, who, project_id, audience, before)


@router.post("/projects/{project_id}/messages", status_code=201, dependencies=TEAM)
def write_message(project_id: uuid.UUID, body: s.MessageIn, who: CurrentUser, db: DB) -> Made:
    return Made(id=messages.write(db, who, project_id, body))


@router.get("/client/projects/{project_id}/messages", dependencies=CLIENT)
def client_messages(
    project_id: uuid.UUID, who: CurrentUser, db: DB, before: datetime | None = None
) -> s.ProjectMessages:
    return messages.listing(db, who, project_id, "client", before)


@router.post("/client/projects/{project_id}/messages", status_code=201, dependencies=CLIENT)
def write_client_message(
    project_id: uuid.UUID, body: s.ClientMessageIn, who: CurrentUser, db: DB
) -> Made:
    return Made(id=messages.write_as_client(db, who, project_id, body.text))


# ---------------------------------------------------------------------------- meetings


@router.get("/projects/{project_id}/meetings", dependencies=TEAM)
def project_meetings(project_id: uuid.UUID, who: CurrentUser, db: DB) -> list[s.MeetingOut]:
    return messages.meetings(db, who, project_id)


@router.post("/projects/{project_id}/meetings", status_code=201, dependencies=TEAM)
def add_meeting(project_id: uuid.UUID, body: s.MeetingIn, who: CurrentUser, db: DB) -> Made:
    return Made(id=messages.add_meeting(db, who, project_id, body))


@router.put("/meetings/{meeting_id}", status_code=204, dependencies=TEAM)
def change_meeting(meeting_id: uuid.UUID, body: s.MeetingChange, who: CurrentUser, db: DB) -> None:
    messages.change_meeting(db, who, meeting_id, body)


@router.post("/meetings/{meeting_id}/share", status_code=204, dependencies=TEAM)
def share_meeting(meeting_id: uuid.UUID, row_version: RowVersion, who: CurrentUser, db: DB) -> None:
    messages.share_meeting(db, who, meeting_id, row_version)


@router.post("/meetings/{meeting_id}/tasks", status_code=201, dependencies=MANAGE)
def task_from_meeting(meeting_id: uuid.UUID, body: s.MeetingTask, who: CurrentUser, db: DB) -> Made:
    return Made(id=messages.add_task(db, who, meeting_id, body))


@router.get("/client/projects/{project_id}/meetings", dependencies=CLIENT)
def client_meetings(project_id: uuid.UUID, db: DB) -> list[s.ClientMeeting]:
    return messages.shared_meetings(db, project_id)


# ---------------------------------------------------------------------------- tasks


@router.put("/project-tasks/{task_id}/needs", status_code=204, dependencies=MANAGE)
def set_needs(task_id: uuid.UUID, body: s.NeedsIn, who: CurrentUser, db: DB) -> None:
    tasks.set_needs(db, who, task_id, body)


@router.get("/project-tasks/{task_id}/files", dependencies=TEAM)
def task_files(task_id: uuid.UUID, who: CurrentUser, db: DB) -> list[s.TaskFileOut]:
    return attachments.listing(db, who, task_id)


@router.post("/project-tasks/{task_id}/files", status_code=201, dependencies=TEAM)
def add_task_file(task_id: uuid.UUID, body: s.TaskFileIn, who: CurrentUser, db: DB) -> Made:
    return Made(id=attachments.add(db, who, task_id, body.upload_id))


@router.get("/task-files/{file_id}", dependencies=TEAM)
def task_file(file_id: uuid.UUID, db: DB) -> FileLink:
    return FileLink(url=attachments.link(db, file_id))


@router.delete("/task-files/{file_id}", status_code=204, dependencies=TEAM)
def drop_task_file(file_id: uuid.UUID, who: CurrentUser, db: DB) -> None:
    attachments.drop(db, who, file_id)


# ---------------------------------------------------------------------------- hours


@router.get("/projects/{project_id}/hours", dependencies=TEAM)
def project_hours(
    project_id: uuid.UUID, month: s.Month, who: CurrentUser, db: DB
) -> s.TimesheetOut:
    return hours.listing(db, who, project_id, month)


@router.post("/projects/{project_id}/hours", status_code=201, dependencies=TEAM)
def add_hours(project_id: uuid.UUID, body: s.HoursIn, who: CurrentUser, db: DB) -> Made:
    return Made(id=hours.add(db, who, project_id, body))


@router.put("/hours/{entry_id}", status_code=204, dependencies=TEAM)
def change_hours(entry_id: uuid.UUID, body: s.HoursChange, who: CurrentUser, db: DB) -> None:
    hours.change(db, who, entry_id, body)


@router.delete("/hours/{entry_id}", status_code=204, dependencies=TEAM)
def drop_hours(entry_id: uuid.UUID, row_version: RowVersion, who: CurrentUser, db: DB) -> None:
    hours.drop(db, who, entry_id, row_version)


@router.post("/projects/{project_id}/hours/close", status_code=204, dependencies=MANAGE)
def close_hours(project_id: uuid.UUID, body: s.CloseHours, who: CurrentUser, db: DB) -> None:
    hours.close(db, who, project_id, body)


@router.post("/projects/{project_id}/hours/export", dependencies=MANAGE, response_class=Response)
def export_hours(project_id: uuid.UUID, body: s.MonthAsk, who: CurrentUser, db: DB) -> Response:
    return Response(
        hours.export(db, who, project_id, body.month),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="hours-{body.month}.csv"'},
    )


# ---------------------------------------------------------------------------- lessons


@router.get("/projects/{project_id}/lessons", dependencies=TEAM)
def project_lessons(project_id: uuid.UUID, who: CurrentUser, db: DB) -> list[s.LessonOut]:
    return lessons.listing(db, who, project_id)


@router.post("/projects/{project_id}/lessons", status_code=201, dependencies=TEAM)
def add_lesson(project_id: uuid.UUID, body: s.LessonIn, who: CurrentUser, db: DB) -> Made:
    return Made(id=lessons.add(db, who, project_id, body))


@router.put("/lessons/{lesson_id}", status_code=204, dependencies=TEAM)
def change_lesson(lesson_id: uuid.UUID, body: s.LessonChange, who: CurrentUser, db: DB) -> None:
    lessons.change(db, who, lesson_id, body)


@router.delete("/lessons/{lesson_id}", status_code=204, dependencies=TEAM)
def drop_lesson(lesson_id: uuid.UUID, row_version: RowVersion, who: CurrentUser, db: DB) -> None:
    lessons.drop(db, who, lesson_id, row_version)


@router.post("/lessons/{lesson_id}/share", status_code=204, dependencies=CHECK)
def share_lesson(lesson_id: uuid.UUID, body: s.LessonShare, who: CurrentUser, db: DB) -> None:
    lessons.share(db, who, lesson_id, body)


@router.post("/shared-lessons/{shared_id}/withdraw", status_code=204, dependencies=CHECK)
def withdraw_lesson(shared_id: uuid.UUID, who: CurrentUser, db: DB) -> None:
    lessons.withdraw(db, who, shared_id)


@router.post("/past-work", dependencies=TEAM)
def past_work(body: s.PastWorkAsk, who: CurrentUser, db: DB) -> s.PastWork:
    """POST, so that what people look for is not in the address and the logs."""
    return lessons.search(db, who, body.text)
