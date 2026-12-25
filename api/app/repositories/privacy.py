"""Reads and writes about one person across the whole schema, and what is old enough to go."""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Sequence
from datetime import datetime
from typing import Any

from sqlalchemy import Select, and_, delete, func, or_, select, update
from sqlalchemy.orm import InstrumentedAttribute

from app.core.db import TenantSession
from app.models import (
    AuditEntry,
    Certificate,
    Consent,
    ConsentNotice,
    Course,
    CourseQuestion,
    CourseVersion,
    Defect,
    DefectEntry,
    Enquiry,
    Enrolment,
    ExternalIdentity,
    FeedSeen,
    Grievance,
    GrievanceEntry,
    Group,
    GroupMember,
    KnowledgeEvent,
    KnowledgeNeed,
    LaunchSession,
    LeaderboardMember,
    LegalHold,
    Lesson,
    LtiGrade,
    MailMessage,
    Nda,
    NdaSignature,
    Nudge,
    Observation,
    OfflinePhone,
    OneTimeCode,
    PackageState,
    PathMember,
    PlaySession,
    PointEntry,
    PrivacyRequest,
    ProjectMeeting,
    ProjectMessage,
    Purge,
    Quotation,
    RecoveryCode,
    Reminder,
    ReportReader,
    RetentionSetting,
    ScenarioAttempt,
    ScenarioVersion,
    ScimUser,
    SessionBooking,
    SharedLesson,
    SignInAttempt,
    StaffAssignment,
    StepAttempt,
    Submission,
    SurveyReceipt,
    TaskFile,
    TestRun,
    Ticket,
    TicketEntry,
    TimeEntry,
    TotpDevice,
    TrainingSession,
    Upload,
    UsageDay,
    User,
    UserLanguage,
    UserSession,
)

# ---------------------------------------------------------------------------- requests


def requests(db: TenantSession, user_id: uuid.UUID | None = None) -> Sequence[PrivacyRequest]:
    q = select(PrivacyRequest).where(PrivacyRequest.tenant_id == db.tenant_id)
    if user_id:
        q = q.where(PrivacyRequest.user_id == user_id)
    return db.scalars(q.order_by(PrivacyRequest.created_at.desc()).limit(500)).all()


def running(db: TenantSession, user_id: uuid.UUID, kind: str) -> PrivacyRequest | None:
    return db.scalars(
        select(PrivacyRequest).where(
            PrivacyRequest.tenant_id == db.tenant_id,
            PrivacyRequest.user_id == user_id,
            PrivacyRequest.kind == kind,
            PrivacyRequest.state.in_(("open", "approved")),
        )
    ).one_or_none()


def unfinished_erasures(db: TenantSession, before: datetime) -> Sequence[PrivacyRequest]:
    return db.scalars(
        select(PrivacyRequest).where(
            PrivacyRequest.tenant_id == db.tenant_id,
            PrivacyRequest.kind == "erasure",
            PrivacyRequest.state == "approved",
            PrivacyRequest.decided_at < before,
        )
    ).all()


def expired_copies(db: TenantSession, now: datetime) -> Sequence[PrivacyRequest]:
    return db.scalars(
        select(PrivacyRequest).where(
            PrivacyRequest.tenant_id == db.tenant_id,
            PrivacyRequest.object_key.is_not(None),
            PrivacyRequest.expires_at < now,
        )
    ).all()


def names(db: TenantSession, ids: Iterable[uuid.UUID]) -> dict[uuid.UUID, str]:
    rows = db.execute(
        select(User.id, User.display_name).where(
            User.tenant_id == db.tenant_id, User.id.in_(list(ids))
        )
    )
    return {r.id: r.display_name for r in rows}


# ---------------------------------------------------------------------------- holds and consent


def holds(db: TenantSession) -> Sequence[LegalHold]:
    q = select(LegalHold).where(LegalHold.tenant_id == db.tenant_id)
    return db.scalars(q.order_by(LegalHold.created_at.desc()).limit(500)).all()


def held(db: TenantSession, user_id: uuid.UUID) -> bool:
    q = select(LegalHold.id).where(
        LegalHold.tenant_id == db.tenant_id,
        LegalHold.lifted_at.is_(None),
        or_(LegalHold.user_id.is_(None), LegalHold.user_id == user_id),
    )
    return db.scalar(q.limit(1)) is not None


def all_held(db: TenantSession) -> bool:
    q = select(LegalHold.id).where(
        LegalHold.tenant_id == db.tenant_id,
        LegalHold.lifted_at.is_(None),
        LegalHold.user_id.is_(None),
    )
    return db.scalar(q.limit(1)) is not None


def notices(db: TenantSession) -> Sequence[ConsentNotice]:
    q = select(ConsentNotice).where(ConsentNotice.tenant_id == db.tenant_id)
    return db.scalars(q.order_by(ConsentNotice.version.desc())).all()


def consents(db: TenantSession, user_id: uuid.UUID) -> Sequence[Consent]:
    q = select(Consent).where(Consent.tenant_id == db.tenant_id, Consent.user_id == user_id)
    return db.scalars(q.order_by(Consent.given_at.desc())).all()


def open_consent(db: TenantSession, user_id: uuid.UUID, purpose: str) -> Consent | None:
    return db.scalars(
        select(Consent)
        .where(
            Consent.tenant_id == db.tenant_id,
            Consent.user_id == user_id,
            Consent.purpose == purpose,
            Consent.withdrawn_at.is_(None),
        )
        .with_for_update()
    ).one_or_none()


def minors(db: TenantSession) -> Sequence[User]:
    return db.scalars(
        select(User)
        .where(User.tenant_id == db.tenant_id, User.is_minor, User.status != "erased")
        .order_by(func.lower(User.display_name), User.id)
        .limit(1000)
    ).all()


# ---------------------------------------------------------------------------- retention


def periods(db: TenantSession, *, lock: bool = False) -> dict[str, RetentionSetting]:
    q = select(RetentionSetting).where(RetentionSetting.tenant_id == db.tenant_id)
    if lock:
        q = q.with_for_update()
    return {r.category: r for r in db.scalars(q)}


def purges(db: TenantSession) -> Sequence[Purge]:
    q = select(Purge).where(Purge.tenant_id == db.tenant_id)
    return db.scalars(q.order_by(Purge.created_at.desc()).limit(200)).all()


def _held_people() -> Select[uuid.UUID | None]:
    return select(LegalHold.user_id).where(
        LegalHold.tenant_id == User.tenant_id,
        LegalHold.lifted_at.is_(None),
        LegalHold.user_id.is_not(None),
    )


#: For each period: what it deletes, by which date, and the column that names a person.
Old = tuple[type[Any], InstrumentedAttribute[Any], InstrumentedAttribute[Any] | None]
OLD: dict[str, tuple[Old, ...]] = {
    "events": (
        (KnowledgeEvent, KnowledgeEvent.at, KnowledgeEvent.actor),
        (KnowledgeNeed, KnowledgeNeed.at, None),
        (PlaySession, PlaySession.started_at, PlaySession.viewer_ref),
    ),
    "security": (
        (UserSession, UserSession.expires_at, UserSession.user_id),
        (OneTimeCode, OneTimeCode.expires_at, OneTimeCode.user_id),
        (MailMessage, MailMessage.created_at, None),
    ),
    "usage": ((UsageDay, UsageDay.day, None),),
    "complaints": ((Grievance, Grievance.resolved_at, Grievance.user_id),),
    "enquiries": ((Enquiry, Enquiry.closed_at, None),),
}


def _old(db: TenantSession, rule: Old, before: datetime) -> list[Any]:
    model, at, person = rule
    where: list[Any] = [
        model.tenant_id == db.tenant_id,
        at < (before.date() if model is UsageDay else before),
    ]
    if person is not None:
        column: Any = User.id if person is getattr(model, "user_id", None) else User.actor_ref
        kept = select(column).where(User.tenant_id == db.tenant_id, User.id.in_(_held_people()))
        ids = list(db.scalars(kept))
        if ids:
            as_text = column is User.actor_ref
            others = person.not_in([str(i) for i in ids] if as_text else ids)
            where.append(or_(person.is_(None), others))
    return where


def count_old(db: TenantSession, category: str, before: datetime) -> dict[str, int]:
    return {
        rule[0].__tablename__: int(
            db.scalar(select(func.count()).select_from(rule[0]).where(*_old(db, rule, before))) or 0
        )
        for rule in OLD[category]
    }


def delete_old(db: TenantSession, category: str, before: datetime) -> dict[str, int]:
    out: dict[str, int] = {}
    for rule in OLD[category]:
        done: Any = db.execute(delete(rule[0]).where(*_old(db, rule, before)))
        out[rule[0].__tablename__] = int(done.rowcount)
    return out


def closed_before(db: TenantSession, before: datetime) -> Sequence[uuid.UUID]:
    return db.scalars(
        select(User.id).where(
            User.tenant_id == db.tenant_id,
            User.status == "deactivated",
            User.closed_at < before,
            User.id.not_in(_held_people()),
        )
    ).all()


# ---------------------------------------------------------------------------- one person


def work_files(db: TenantSession, user_id: uuid.UUID) -> Sequence[Upload]:
    """What the person handed in. Files they added to a course belong to the organisation."""
    return db.scalars(
        select(Upload).where(
            Upload.tenant_id == db.tenant_id, Upload.created_by == user_id, Upload.kind == "work"
        )
    ).all()


def shared_object(db: TenantSession, row: Upload) -> bool:
    """Equal files are stored once, so somebody else's may be the same object."""
    q = select(Upload.id).where(
        Upload.tenant_id == db.tenant_id,
        Upload.object_key == row.object_key,
        Upload.created_by.is_distinct_from(row.created_by),
    )
    return db.scalar(q.limit(1)) is not None


BY_USER: tuple[type[Any], ...] = (
    UserLanguage, UserSession, OneTimeCode, RecoveryCode, TotpDevice, ExternalIdentity, ScimUser,
    SignInAttempt, StaffAssignment, GroupMember, PathMember, LeaderboardMember, ReportReader,
    SurveyReceipt, PointEntry, FeedSeen, CourseQuestion, OfflinePhone,
)  # fmt: skip


def erase_rows(db: TenantSession, user: User) -> None:
    """Everything outside the person's own row that names them or holds their words."""
    tid = db.tenant_id
    for model in BY_USER:
        db.execute(delete(model).where(model.tenant_id == tid, model.user_id == user.id))
    ref = str(user.actor_ref)
    for viewed in (LaunchSession, PlaySession):
        db.execute(delete(viewed).where(viewed.tenant_id == tid, viewed.viewer_ref == ref))
    enrolments = select(Enrolment.id).where(
        Enrolment.tenant_id == tid, Enrolment.user_id == user.id
    )
    for sent in (LtiGrade, Nudge, Reminder):
        db.execute(delete(sent).where(sent.tenant_id == tid, sent.enrolment_id.in_(enrolments)))
    attempts = select(StepAttempt.id).where(
        StepAttempt.tenant_id == tid, StepAttempt.enrolment_id.in_(enrolments)
    )
    # Which answers were right stays, for the course report. What was typed goes.
    db.execute(
        update(StepAttempt)
        .where(StepAttempt.tenant_id == tid, StepAttempt.id.in_(attempts))
        .values(state=StepAttempt.state.op("-")("answers"))
    )
    empties: tuple[tuple[type[Any], Any, dict[str, Any]], ...] = (
        (PackageState, PackageState.attempt_id.in_(attempts), {"values": {}}),
        (
            Submission,
            Submission.user_id == user.id,
            {"text": "", "feedback": "", "upload_id": None},
        ),
        (SessionBooking, SessionBooking.user_id == user.id, {"comment": ""}),
        (Observation, Observation.user_id == user.id, {"note": ""}),
        (Certificate, Certificate.user_id == user.id, {"holder": ""}),
        (Consent, Consent.user_id == user.id, {"evidence": ""}),
        (PrivacyRequest, PrivacyRequest.user_id == user.id, {"note": ""}),
        (LegalHold, LegalHold.user_id == user.id, {"reason": ""}),
    )
    # The complaint stays, with its dates and outcome, but not its words.
    filed = select(Grievance.id).where(Grievance.tenant_id == tid, Grievance.user_id == user.id)
    empties += (
        (GrievanceEntry, GrievanceEntry.grievance_id.in_(filed), {"text": "", "by_name": ""}),
        (GrievanceEntry, GrievanceEntry.by_ref == ref, {"by_name": ""}),
        (Grievance, Grievance.user_id == user.id, {"text": "", "name": "", "email": None}),
    )
    for model, where, values in empties:
        db.execute(update(model).where(model.tenant_id == tid, where).values(**values))
    db.execute(
        update(Consent)
        .where(Consent.tenant_id == tid, Consent.user_id == user.id, Consent.withdrawn_at.is_(None))
        .values(withdrawn_at=func.now(), withdrawn_by_ref="")
    )


def about(db: TenantSession, user: User) -> dict[str, list[dict[str, Any]]]:
    """All that is kept about one person. Columns are named one by one, so nobody else shows up."""
    tid, uid, ref = db.tenant_id, user.id, str(user.actor_ref)

    def rows(q: Any) -> list[dict[str, Any]]:
        return [dict(r._mapping) for r in db.execute(q)]

    title = (
        select(CourseVersion.title)
        .where(
            CourseVersion.tenant_id == Enrolment.tenant_id, CourseVersion.id == Enrolment.version_id
        )
        .scalar_subquery()
        .label("course")
    )
    mine = select(Enrolment.id).where(Enrolment.tenant_id == tid, Enrolment.user_id == uid)
    of_course = (Course.tenant_id == tid, Course.id == CourseQuestion.course_id)
    at_session = (
        TrainingSession.tenant_id == tid,
        TrainingSession.id == SessionBooking.session_id,
    )
    of_scenario = (
        ScenarioVersion.tenant_id == tid,
        ScenarioVersion.id == ScenarioAttempt.version_id,
    )
    of_attempt = (StepAttempt.tenant_id == tid, StepAttempt.id == PackageState.attempt_id)
    of_grievance = (
        Grievance.tenant_id == tid,
        Grievance.id == GrievanceEntry.grievance_id,
    )
    return {
        "Complaints": rows(
            select(
                Grievance.number,
                Grievance.topic,
                Grievance.text,
                Grievance.state,
                Grievance.received_at,
                Grievance.resolved_at,
                Grievance.outcome,
            ).where(Grievance.tenant_id == tid, Grievance.user_id == uid)
        ),
        "Messages about complaints": rows(
            select(
                Grievance.number,
                GrievanceEntry.kind,
                GrievanceEntry.text,
                GrievanceEntry.at,
            )
            .join(Grievance, and_(*of_grievance))
            .where(
                GrievanceEntry.tenant_id == tid,
                Grievance.user_id == uid,
                GrievanceEntry.kind != "note",
            )
            .order_by(GrievanceEntry.at)
        ),
        "Review languages": rows(
            select(UserLanguage.language).where(
                UserLanguage.tenant_id == tid, UserLanguage.user_id == uid
            )
        ),
        "Groups": rows(
            select(Group.name, GroupMember.teaches)
            .join(
                GroupMember,
                (Group.tenant_id == GroupMember.tenant_id) & (Group.id == GroupMember.group_id),
            )
            .where(GroupMember.tenant_id == tid, GroupMember.user_id == uid)
        ),
        "Consent": rows(
            select(Consent.purpose, Consent.method, Consent.given_at, Consent.withdrawn_at).where(
                Consent.tenant_id == tid, Consent.user_id == uid
            )
        ),
        "Devices signed in": rows(
            select(
                UserSession.user_agent,
                UserSession.created_at,
                UserSession.last_seen_at,
                UserSession.revoked_at,
            ).where(UserSession.tenant_id == tid, UserSession.user_id == uid)
        ),
        "Phones with an offline copy": rows(
            select(OfflinePhone.language, OfflinePhone.synced_at).where(
                OfflinePhone.tenant_id == tid, OfflinePhone.user_id == uid
            )
        ),
        "Linked accounts": rows(
            select(
                ExternalIdentity.kind,
                ExternalIdentity.issuer,
                ExternalIdentity.subject,
                ExternalIdentity.created_at,
            ).where(ExternalIdentity.tenant_id == tid, ExternalIdentity.user_id == uid)
        ),
        "Courses": rows(
            select(
                title,
                Enrolment.source,
                Enrolment.due_on,
                Enrolment.started_at,
                Enrolment.completed_at,
                Enrolment.removed_at,
            ).where(Enrolment.tenant_id == tid, Enrolment.user_id == uid)
        ),
        "Attempts": rows(
            select(
                StepAttempt.step_key,
                StepAttempt.number,
                StepAttempt.completed,
                StepAttempt.passed,
                StepAttempt.score,
                StepAttempt.seconds,
                StepAttempt.started_at,
                StepAttempt.finished_at,
                StepAttempt.state,
            ).where(StepAttempt.tenant_id == tid, StepAttempt.enrolment_id.in_(mine))
        ),
        "Package results": rows(
            select(
                PackageState.item_id,
                PackageState.completed,
                PackageState.passed,
                PackageState.score,
                PackageState.seconds,
                PackageState.values,
            )
            .join(StepAttempt, of_attempt[0] & of_attempt[1])
            .where(PackageState.tenant_id == tid, StepAttempt.enrolment_id.in_(mine))
        ),
        "Work handed in": rows(
            select(
                Submission.submitted_at,
                Submission.text,
                Submission.state,
                Submission.marks,
                Submission.feedback,
                Submission.graded_at,
            ).where(Submission.tenant_id == tid, Submission.user_id == uid)
        ),
        "Certificates": rows(
            select(
                Certificate.number,
                Certificate.holder,
                Certificate.title,
                Certificate.issued_at,
                Certificate.expires_on,
                Certificate.revoked_at,
            ).where(Certificate.tenant_id == tid, Certificate.user_id == uid)
        ),
        "Live sessions": rows(
            select(
                TrainingSession.title,
                TrainingSession.starts_at,
                SessionBooking.state,
                SessionBooking.attended,
                SessionBooking.rating,
                SessionBooking.comment,
            )
            .join(TrainingSession, at_session[0] & at_session[1])
            .where(SessionBooking.tenant_id == tid, SessionBooking.user_id == uid)
        ),
        "Practice": rows(
            select(
                ScenarioVersion.title,
                ScenarioAttempt.mode,
                ScenarioAttempt.state,
                ScenarioAttempt.choices,
                ScenarioAttempt.score,
                ScenarioAttempt.passed,
                ScenarioAttempt.started_at,
                ScenarioAttempt.finished_at,
            )
            .join(ScenarioVersion, of_scenario[0] & of_scenario[1])
            .where(ScenarioAttempt.tenant_id == tid, ScenarioAttempt.user_id == uid)
        ),
        "Observations at work": rows(
            select(Observation.day, Observation.results, Observation.note).where(
                Observation.tenant_id == tid, Observation.user_id == uid
            )
        ),
        "Questions asked": rows(
            select(Course.code, CourseQuestion.text, CourseQuestion.asked_at, CourseQuestion.answer)
            .join(Course, of_course[0] & of_course[1])
            .where(CourseQuestion.tenant_id == tid, CourseQuestion.user_id == uid)
        ),
        "Points": rows(
            select(PointEntry.day, PointEntry.kind, PointEntry.points).where(
                PointEntry.tenant_id == tid, PointEntry.user_id == uid
            )
        ),
        "Guides opened": rows(
            select(
                KnowledgeEvent.at,
                KnowledgeEvent.event_name,
                KnowledgeEvent.channel,
                KnowledgeEvent.object_id,
                KnowledgeEvent.language,
            ).where(KnowledgeEvent.tenant_id == tid, KnowledgeEvent.actor == ref)
        ),
        "Agreements signed": rows(
            select(Nda.title, NdaSignature.name, NdaSignature.job_title, NdaSignature.at)
            .join(Nda, (Nda.tenant_id == tid) & (Nda.id == NdaSignature.nda_id))
            .where(NdaSignature.tenant_id == tid, NdaSignature.by_ref == ref)
        ),
        "Quotations answered": rows(
            select(
                Quotation.title, Quotation.state, Quotation.decided_by_name, Quotation.decided_at
            ).where(Quotation.tenant_id == tid, Quotation.decided_by_ref == ref)
        ),
        "Support tickets raised": rows(
            select(Ticket.title, Ticket.body, Ticket.state, Ticket.raised_on).where(
                Ticket.tenant_id == tid, Ticket.raised_by_ref == ref
            )
        ),
        "Messages in support tickets": rows(
            select(TicketEntry.text, TicketEntry.at).where(
                TicketEntry.tenant_id == tid,
                TicketEntry.by_ref == ref,
                TicketEntry.kind.in_(("message", "reopened")),
            )
        ),
        "Defects reported": rows(
            select(Defect.title, Defect.body, Defect.severity, Defect.created_at).where(
                Defect.tenant_id == tid, Defect.reported_by_ref == ref
            )
        ),
        "Written about defects": rows(
            select(DefectEntry.kind, DefectEntry.text, DefectEntry.at).where(
                DefectEntry.tenant_id == tid, DefectEntry.by_ref == ref, DefectEntry.text != ""
            )
        ),
        "Test runs": rows(
            select(TestRun.device, TestRun.started_at, TestRun.finished_at).where(
                TestRun.tenant_id == tid, TestRun.by_ref == ref
            )
        ),
        "Messages in projects": rows(
            select(ProjectMessage.audience, ProjectMessage.text, ProjectMessage.at).where(
                ProjectMessage.tenant_id == tid, ProjectMessage.by_ref == ref
            )
        ),
        "Notes of meetings": rows(
            select(ProjectMeeting.title, ProjectMeeting.held_on, ProjectMeeting.notes).where(
                ProjectMeeting.tenant_id == tid, ProjectMeeting.by_ref == ref
            )
        ),
        "Hours": rows(
            select(TimeEntry.day, TimeEntry.hours, TimeEntry.note).where(
                TimeEntry.tenant_id == tid, TimeEntry.by_ref == ref
            )
        ),
        "Files added to tasks": rows(
            select(Upload.filename, TaskFile.at)
            .join(Upload, (Upload.tenant_id == tid) & (Upload.id == TaskFile.upload_id))
            .where(TaskFile.tenant_id == tid, TaskFile.by_ref == ref)
        ),
        "Lessons": rows(
            select(Lesson.title, Lesson.happened, Lesson.advice, Lesson.created_at).where(
                Lesson.tenant_id == tid, Lesson.by_ref == ref
            )
        ),
        "Lessons in Swift's collection": rows(
            select(
                SharedLesson.title, SharedLesson.happened, SharedLesson.advice, SharedLesson.at
            ).where(SharedLesson.tenant_id == tid, SharedLesson.written_by_ref == ref)
        ),
        "Requests about your data": rows(
            select(
                PrivacyRequest.kind,
                PrivacyRequest.state,
                PrivacyRequest.created_at,
                PrivacyRequest.note,
                PrivacyRequest.reason,
            ).where(PrivacyRequest.tenant_id == tid, PrivacyRequest.user_id == uid)
        ),
        "Recorded actions": rows(
            select(AuditEntry.at, AuditEntry.action, AuditEntry.entity_type)
            .where(
                AuditEntry.tenant_id == tid,
                or_(
                    AuditEntry.actor_ref == ref,
                    (AuditEntry.entity_type == "user") & (AuditEntry.entity_id == str(uid)),
                ),
            )
            .order_by(AuditEntry.seq)
        ),
    }
