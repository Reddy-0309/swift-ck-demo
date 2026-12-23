"""Writing courses, and the material that they use."""

from __future__ import annotations

import uuid

from fastapi import APIRouter

from app.api.deps import DB, CurrentUser, needs
from app.core.capabilities import Cap
from app.schemas import learn as s
from app.schemas.knowledge import Versioned
from app.services.learn import courses, courseware, enrolment, questions, videos

router = APIRouter(prefix="/api", tags=["courses"])
MANAGE = needs(Cap.COURSE_MANAGE)
SEE = needs(Cap.COURSE_MANAGE, Cap.ENROLMENT_MANAGE)
#: Films and packages are also made in projects, before any course uses them.
FILES = needs(Cap.COURSE_MANAGE, Cap.MEDIA_PRODUCE, Cap.PROJECT_MANAGE)


@router.get("/courses", dependencies=SEE)
def list_courses(db: DB) -> list[s.CourseListed]:
    return courses.listing(db)


@router.post("/courses", status_code=201, dependencies=MANAGE)
def new_course(body: s.CourseNew, who: CurrentUser, db: DB) -> s.CourseOut:
    made = courses.create(
        db, who, code=body.code, title=body.title, language=body.language, track=body.track
    )
    return courses.shown(db, made.id)


@router.get("/courses/{course_id}", dependencies=SEE)
def get_course(course_id: uuid.UUID, db: DB) -> s.CourseOut:
    return courses.shown(db, course_id)


@router.put("/courses/{course_id}", dependencies=MANAGE)
def change_course(
    course_id: uuid.UUID, body: s.CourseChange, who: CurrentUser, db: DB
) -> s.CourseOut:
    courses.change(
        db, who, course_id, track=body.track, visibility=body.visibility, requires=body.requires,
        group_ids=body.group_ids, row_version=body.row_version,
    )  # fmt: skip
    return courses.shown(db, course_id)


@router.post("/courses/{course_id}/archive", dependencies=MANAGE)
def archive_course(course_id: uuid.UUID, who: CurrentUser, db: DB) -> s.CourseOut:
    courses.archive(db, who, course_id)
    return courses.shown(db, course_id)


@router.post("/courses/{course_id}/draft", status_code=201, dependencies=MANAGE)
def new_draft(course_id: uuid.UUID, who: CurrentUser, db: DB) -> s.CourseOut:
    courses.start_draft(db, who, course_id)
    return courses.shown(db, course_id)


@router.put("/course-versions/{version_id}", dependencies=MANAGE)
def save_draft(version_id: uuid.UUID, body: s.VersionIn, who: CurrentUser, db: DB) -> s.CourseOut:
    return courses.shown(db, courses.save(db, who, version_id, body).course_id)


@router.post("/course-versions/{version_id}/publish", dependencies=MANAGE)
def publish(version_id: uuid.UUID, body: Versioned, who: CurrentUser, db: DB) -> s.CourseOut:
    return courses.shown(db, courses.publish(db, who, version_id, body.row_version).course_id)


@router.delete("/course-versions/{version_id}", status_code=204, dependencies=MANAGE)
def discard_draft(version_id: uuid.UUID, who: CurrentUser, db: DB) -> None:
    courses.discard(db, who, version_id)


@router.get("/course-guides", dependencies=MANAGE)
def list_course_guides(db: DB) -> list[s.GuideChoice]:
    """Published guides that a step can link to. Titles only."""
    return courses.linkable(db)


@router.post("/courses/{course_id}/move", dependencies=needs(Cap.ENROLMENT_MANAGE))
def move_people(course_id: uuid.UUID, who: CurrentUser, db: DB) -> s.Moved:
    """Everyone in progress goes on with the newest version."""
    return s.Moved(moved=enrolment.move_to_newest(db, who, course_id))


# ---------------------------------------------------------------------------- question banks


@router.get("/question-banks", dependencies=MANAGE)
def list_banks(db: DB) -> list[s.BankListed]:
    return questions.listing(db)


@router.post("/question-banks", status_code=201, dependencies=MANAGE)
def new_bank(body: s.BankIn, who: CurrentUser, db: DB) -> s.BankOut:
    return questions.shown(db, questions.save_bank(db, who, None, body))


@router.get("/question-banks/{bank_id}", dependencies=MANAGE)
def get_bank(bank_id: uuid.UUID, db: DB) -> s.BankOut:
    return questions.shown(db, questions.get_bank(db, bank_id))


@router.put("/question-banks/{bank_id}", dependencies=MANAGE)
def save_bank(bank_id: uuid.UUID, body: s.BankIn, who: CurrentUser, db: DB) -> s.BankOut:
    return questions.shown(db, questions.save_bank(db, who, bank_id, body))


# ---------------------------------------------------------------------------- packages


@router.get("/courseware", dependencies=FILES)
def list_courseware(db: DB) -> list[s.CoursewareOut]:
    return courseware.listing(db)


@router.post("/courseware", status_code=201, dependencies=FILES)
def add_courseware(body: s.FileNew, who: CurrentUser, db: DB) -> s.CoursewareOut:
    return courseware.out(
        courseware.add(db, who, upload_id=body.upload_id, title=body.title)
    )  # fmt: skip


@router.post("/courseware/{courseware_id}/preview", status_code=201, dependencies=FILES)
def preview_courseware(courseware_id: uuid.UUID, who: CurrentUser, db: DB) -> s.LaunchOut:
    """Opens the package. Nothing it reports is kept."""
    return courseware.preview(db, who, courseware_id)


# ---------------------------------------------------------------------------- video


@router.get("/videos", dependencies=FILES)
def list_videos(db: DB) -> list[s.VideoOut]:
    return videos.listing(db)


@router.post("/videos", status_code=201, dependencies=FILES)
def add_video(body: s.VideoNew, who: CurrentUser, db: DB) -> s.VideoOut:
    row = videos.add(
        db, who, upload_id=body.upload_id, title=body.title, watermark=body.watermark
    )  # fmt: skip
    return videos.out(db, [row])[0]


@router.put("/videos/{video_id}/captions", dependencies=FILES)
def save_captions(
    video_id: uuid.UUID, body: s.CaptionsIn, who: CurrentUser, db: DB
) -> s.CaptionsSaved:
    """Nothing is saved while the file has mistakes. The reply names their lines."""
    return videos.save_captions(db, who, video_id, language=body.language, text=body.text)


@router.post("/videos/{video_id}/play", status_code=201, dependencies=FILES)
def preview_video(video_id: uuid.UUID, who: CurrentUser, db: DB) -> s.PlayOut:
    return videos.play(db, who, videos.get(db, video_id))


@router.get("/usage", dependencies=needs(Cap.USAGE_VIEW))
def usage(db: DB) -> list[s.UsageOut]:
    """What was used on each day, for ninety days."""
    return [s.UsageOut.model_validate(x) for x in videos.usage(db)]
