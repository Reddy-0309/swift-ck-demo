"""Roles are bundles of capabilities (PRD §8). Code checks capabilities only."""

from __future__ import annotations

import enum


class Cap(enum.StrEnum):
    KNOWLEDGE_QUERY = "knowledge.query"
    PRACTICE_ATTEMPT = "practice.attempt"
    COURSE_LEARN = "course.learn"
    ORG_MANAGE = "org.manage"
    USER_MANAGE = "user.manage"
    HOST_MANAGE = "host.manage"
    AUDIT_VIEW = "audit.view"
    PORTFOLIO_VIEW = "portfolio.view"
    PRIVACY_MANAGE = "privacy.manage"
    PRIVACY_REQUEST = "privacy.request"
    RETENTION_MANAGE = "retention.manage"
    USAGE_VIEW = "usage.view"
    PACKAGE_EXPORT = "package.export"
    PACKAGE_DOWNLOAD = "package.download"
    PROJECT_MANAGE = "project.manage"
    MILESTONE_MANAGE = "milestone.manage"
    MILESTONE_SIGNOFF = "milestone.signoff"
    CHANGE_REQUEST_MANAGE = "change_request.manage"
    REVIEW_MODERATE = "review.moderate"
    REVIEW_COMMENT = "review.comment"
    SOURCE_UPLOAD = "source.upload"
    DRAFT_EDIT = "draft.edit"
    STORYBOARD_EDIT = "storyboard.edit"
    LANGUAGE_DRAFT = "language.draft"
    LANGUAGE_APPROVE = "language.approve"
    HAZARD_CHECK = "hazard.check"
    VERSION_REVIEW = "version.review"
    SCENARIO_MANAGE = "scenario.manage"
    COURSE_MANAGE = "course.manage"
    ENROLMENT_MANAGE = "enrolment.manage"
    QA_SIGNOFF = "qa.signoff"
    KNOWLEDGE_READ = "knowledge.read"
    MEDIA_PRODUCE = "media.produce"
    MEDIA_APPROVE = "media.approve"
    ASSET_MANAGE = "asset.manage"
    RIGHTS_MANAGE = "rights.manage"
    ANALYTICS_VIEW = "analytics.view"
    REPORT_EXPORT = "report.export"
    BRANDING_MANAGE = "branding.manage"
    SSO_MANAGE = "sso.manage"
    SESSION_MANAGE = "session.manage"
    SESSION_APPROVE = "session.approve"
    SESSION_RUN = "session.run"
    ATTENDANCE_RECORD = "attendance.record"
    ASSIGNMENT_GRADE = "assignment.grade"
    TEAM_VIEW = "team.view"
    OBSERVATION_RECORD = "observation.record"
    LEARNER_NUDGE = "learner.nudge"
    ENQUIRY_MANAGE = "enquiry.manage"
    NDA_MANAGE = "nda.manage"
    NDA_APPROVE = "nda.approve"
    NDA_SIGN = "nda.sign"
    QUOTE_MANAGE = "quote.manage"
    QUOTE_ACCEPT = "quote.accept"
    ORDER_PLACE = "order.place"
    ORDER_VERIFY = "order.verify"
    START_WAIVE = "start.waive"
    INVOICE_MANAGE = "invoice.manage"
    INVOICE_VIEW = "invoice.view"
    BILLING_APPROVE = "billing.approve"
    TICKET_MANAGE = "ticket.manage"
    TICKET_RAISE = "ticket.raise"


BASELINE = frozenset({Cap.KNOWLEDGE_QUERY, Cap.PRACTICE_ATTEMPT, Cap.COURSE_LEARN})

ROLE_CAPS: dict[str, frozenset[Cap]] = {
    "admin": frozenset(
        {
            Cap.ORG_MANAGE,
            Cap.USER_MANAGE,
            Cap.HOST_MANAGE,
            Cap.AUDIT_VIEW,
            Cap.PORTFOLIO_VIEW,
            Cap.PRIVACY_MANAGE,
            Cap.RETENTION_MANAGE,
            Cap.USAGE_VIEW,
            Cap.PACKAGE_EXPORT,
            Cap.NDA_APPROVE,
            Cap.NDA_SIGN,
            Cap.START_WAIVE,
            Cap.BILLING_APPROVE,
        }
    ),
    "sales": frozenset({Cap.ENQUIRY_MANAGE, Cap.NDA_MANAGE, Cap.QUOTE_MANAGE}),
    "finance": frozenset({Cap.ORDER_VERIFY, Cap.INVOICE_MANAGE}),
    "project_manager": frozenset(
        {
            Cap.PROJECT_MANAGE,
            Cap.MILESTONE_MANAGE,
            Cap.CHANGE_REQUEST_MANAGE,
            Cap.TICKET_MANAGE,
            Cap.REVIEW_MODERATE,
            Cap.USAGE_VIEW,
            Cap.PORTFOLIO_VIEW,
        }
    ),
    "instructional_designer": frozenset(
        {
            Cap.KNOWLEDGE_READ,
            Cap.SOURCE_UPLOAD,
            Cap.DRAFT_EDIT,
            Cap.STORYBOARD_EDIT,
            Cap.LANGUAGE_DRAFT,
            Cap.SCENARIO_MANAGE,
            Cap.COURSE_MANAGE,
        }
    ),
    "qa_reviewer": frozenset({Cap.QA_SIGNOFF, Cap.KNOWLEDGE_READ}),
    "sme": frozenset(
        {
            Cap.KNOWLEDGE_READ,
            Cap.VERSION_REVIEW,
            Cap.DRAFT_EDIT,
            Cap.MEDIA_APPROVE,
            Cap.PACKAGE_EXPORT,
            Cap.AUDIT_VIEW,
        }
    ),
    "bilingual_reviewer": frozenset({Cap.KNOWLEDGE_READ, Cap.LANGUAGE_DRAFT, Cap.LANGUAGE_APPROVE}),
    "hazard_reviewer": frozenset({Cap.KNOWLEDGE_READ, Cap.HAZARD_CHECK}),
    "media_producer": frozenset(
        {Cap.KNOWLEDGE_READ, Cap.MEDIA_PRODUCE, Cap.ASSET_MANAGE, Cap.RIGHTS_MANAGE}
    ),
    "analyst": frozenset({Cap.ANALYTICS_VIEW, Cap.PORTFOLIO_VIEW, Cap.REPORT_EXPORT}),
    "client_admin": frozenset(
        {
            Cap.USER_MANAGE,
            Cap.COURSE_MANAGE,
            Cap.ENROLMENT_MANAGE,
            Cap.BRANDING_MANAGE,
            Cap.SSO_MANAGE,
            Cap.ANALYTICS_VIEW,
            Cap.AUDIT_VIEW,
            Cap.PACKAGE_DOWNLOAD,
            Cap.PRIVACY_REQUEST,
            Cap.NDA_SIGN,
            Cap.QUOTE_ACCEPT,
            Cap.ORDER_PLACE,
            Cap.INVOICE_VIEW,
            Cap.TICKET_RAISE,
        }
    ),
    "learning_lead": frozenset(
        {
            Cap.COURSE_MANAGE,
            Cap.ENROLMENT_MANAGE,
            Cap.SESSION_MANAGE,
            Cap.ANALYTICS_VIEW,
            Cap.REPORT_EXPORT,
            Cap.TICKET_RAISE,
        }
    ),
    "manager": frozenset(
        {Cap.TEAM_VIEW, Cap.OBSERVATION_RECORD, Cap.SESSION_APPROVE, Cap.LEARNER_NUDGE}
    ),
    "client_reviewer": frozenset({Cap.REVIEW_COMMENT, Cap.MILESTONE_SIGNOFF}),
    "instructor": frozenset({Cap.SESSION_RUN, Cap.ATTENDANCE_RECORD, Cap.ASSIGNMENT_GRADE}),
    "worker": frozenset(),
}

#: Approval roles. D-02: client experts may hold them, but only Swift admins grant them.
GOVERNANCE_ROLES = frozenset({"sme", "bilingual_reviewer", "hazard_reviewer"})
CLIENT_ROLES = frozenset(
    {"client_admin", "learning_lead", "manager", "client_reviewer", "instructor", "worker"}
)
SWIFT_ROLES = frozenset(ROLE_CAPS) - CLIENT_ROLES
ALLOWED_ROLES = {"swift": SWIFT_ROLES, "client": CLIENT_ROLES | GOVERNANCE_ROLES}
ADMIN_ROLE = {"swift": "admin", "client": "client_admin"}
#: Always need a second factor, whatever the organisation's settings say.
MFA_ALWAYS = frozenset({"admin"})
#: D-19: these need one too, but get some days to set it up.
MFA_AFTER_NOTICE = {"swift": SWIFT_ROLES, "client": frozenset({"client_admin"})}


def capabilities(roles: list[str]) -> frozenset[Cap]:
    return BASELINE.union(*(ROLE_CAPS.get(r, frozenset()) for r in roles))
