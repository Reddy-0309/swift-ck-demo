"""Outgoing mail. The message is stored sealed, sent by the worker, then cleared."""

from __future__ import annotations

import uuid

from app.core.config import get_settings
from app.core.db import TenantSession
from app.core.security import seal, unseal, utcnow
from app.models import MailMessage, Organisation
from app.repositories import ops

TEMPLATES: dict[str, tuple[str, str]] = {
    "invite": (
        "Your {org} account on Swift Platform",
        "Hello {name},\n\nAn account was created for you.\n\n"
        "Organisation: {code_org}\nSign-in name: {login}\nOne-time code: {code}\n\n"
        "Open {link} and choose a password. The code works once and expires in {hours} hours.\n",
    ),
    "reset": (
        "Reset your Swift Platform password",
        "Hello {name},\n\nUse this code to choose a new password.\n\n"
        "Organisation: {code_org}\nSign-in name: {login}\nOne-time code: {code}\n\n"
        "Open {link}. The code works once and expires in {hours} hours.\n"
        "If you did not ask for this, you can ignore this message.\n",
    ),
    "due": (
        "{course} is due on {due}",
        "Hello {name},\n\nPlease finish the course {course} by {due}.\n\nOpen {link}\n\n{org}\n",
    ),
    "overdue": (
        "{course} is overdue",
        "Hello {name},\n\nThe course {course} was due on {due}. Please finish it soon.\n\n"
        "Open {link}\n\n{org}\n",
    ),
    "nudge": (
        "Please go on with {course}",
        "Hello {name},\n\nYour manager asks you to go on with the course {course}. If something "
        "stops you, tell them.\n\nOpen {link}\n\n{org}\n",
    ),
    "report_ready": (
        "The training report for {quarter} is ready",
        "Hello {name},\n\nThe report for {quarter} is ready. Sign in to download it.\n\n"
        "Open {link}\n\n{org}\n",
    ),
    "privacy_answer": (
        "Your request about your personal data",
        "Hello {name},\n\n{outcome}\n\n{reason}\n\nOpen {link}\n\n{org}\n",
    ),
    "grievance_receipt": (
        "We received your complaint",
        "Hello,\n\nWe received your complaint. This message is automatic. A person will answer "
        "within 72 hours.\n\nYour code: {code}\nOrganisation: {code_org}\n\nKeep the code. With it "
        "you can read the answer without an account.\n\nOpen {link}\n\n{org}\n",
    ),
    "grievance_answer": (
        "There is an answer to your complaint",
        "Hello,\n\nSomebody answered your complaint. For your privacy, the answer is not in this "
        "message.\n\nOpen {link}\n\n{org}\n",
    ),
    "grievance_new": (
        "New complaint {number}",
        "Hello,\n\nComplaint {number} arrived. Answer within 72 hours.\n\nOpen {link}\n\n{org}\n",
    ),
    "grievance_replied": (
        "New message on complaint {number}",
        "Hello,\n\nThe person who sent complaint {number} wrote again.\n\nOpen {link}\n\n{org}\n",
    ),
    "grievance_due": (
        "Complaint {number}: less than {hours} hours left",
        "Hello,\n\nLess than {hours} hours are left for {clock} on complaint {number}.\n\n"
        "Open {link}\n\n{org}\n",
    ),
    "grievance_missed": (
        "Late: complaint {number} at {about}",
        "Hello,\n\nThe time for {clock} on complaint {number} at {about} has passed. Please make "
        "sure that somebody answers today.\n\nOpen {link}\n\n{org}\n",
    ),
    "usage": (
        "{about} has used {percent}% of its {what}",
        "Hello,\n\n{about} has used {percent}% or more of the {what} in its plan this month. "
        "Nothing was stopped.\n\nOpen {link}\n\n{org}\n",
    ),
    "seat": (
        "You have a seat: {session}",
        "Hello {name},\n\nA seat is free and it is yours: {session}, {when}. {place}\n\n"
        "If you cannot come, give the seat back so that somebody else can use it.\n\n"
        "Open {link}\n\n{org}\n",
    ),
    "session_changed": (
        "Changed: {session}",
        "Hello {name},\n\n{session} was changed. It is now {when}. {place}\n\n"
        "Open {link}\n\n{org}\n",
    ),
    "session_cancelled": (
        "Cancelled: {session}",
        "Hello {name},\n\n{session}, planned for {when}, does not take place. "
        "Please choose another date.\n\nOpen {link}\n\n{org}\n",
    ),
    "build_shared": (
        "For your review: {deliverable}",
        "Hello {name},\n\nBuild {number} of {deliverable} is ready for your review. It belongs to "
        "the project {project}.\n\nOpen {link}\n\n{org}\n",
    ),
    "change_estimated": (
        "Your decision is needed: {change}",
        "Hello {name},\n\nWe estimated the change {change} for the project {project}. "
        "Work starts after you accept it.\n\nOpen {link}\n\n{org}\n",
    ),
    "tasks_soon": (
        "Due soon: {count} of your tasks",
        "Hello {name},\n\nThese tasks are due soon: {tasks}\n\nOpen {link}\n\n{org}\n",
    ),
    "tasks_late": (
        "Overdue: {count} tasks",
        "Hello {name},\n\nThese tasks are past their due date: {tasks}\n\nYou own them, or you "
        "manage their project.\n\nOpen {link}\n\n{org}\n",
    ),
    "client_proposed": (
        "New client to approve: {company}",
        "Hello {name},\n\n{company} is proposed as a new client. Please approve it, or send it "
        "back.\n\nOpen {link}\n\n{org}\n",
    ),
    "nda_sent": (
        "For your signature: confidentiality agreement",
        "Hello {name},\n\nA confidentiality agreement for {client} is ready. Read it and sign it "
        "in the platform. You need an authenticator app for that.\n\nOpen {link}\n\n{org}\n",
    ),
    "nda_countersign": (
        "Signed by {client}: confidentiality agreement",
        "Hello {name},\n\n{client} has signed the confidentiality agreement. Open the client and "
        "sign it for Swift.\n\nOpen {link}\n\n{org}\n",
    ),
    "quotation_sent": (
        "For your decision: quotation {code}",
        "Hello {name},\n\nThe quotation {code} is ready. Read it, then accept or decline it in the "
        "platform.\n\nOpen {link}\n\n{org}\n",
    ),
    "quotation_accepted": (
        "Accepted: quotation {code}",
        "Hello {name},\n\n{client} accepted the quotation {code}. The purchase order comes next."
        "\n\nOpen {link}\n\n{org}\n",
    ),
    "quotation_declined": (
        "Declined: quotation {code}",
        "Hello {name},\n\n{client} declined the quotation {code}. The reason is on its page."
        "\n\nOpen {link}\n\n{org}\n",
    ),
    "invoice_issued": (
        "Invoice {code}",
        "Hello {name},\n\nThe invoice {code} is ready. The platform shows it with the last day to "
        "pay and the bank account.\n\nOpen {link}\n\n{org}\n",
    ),
    "invoice_credited": (
        "Credit note {code} for invoice {invoice}",
        "Hello {name},\n\nThe credit note {code} cancels the invoice {invoice}. Do not pay that "
        "invoice.\n\nOpen {link}\n\n{org}\n",
    ),
    "care_ordered": (
        "{client} ordered a year of maintenance",
        "Hello {name},\n\n{client} ordered maintenance for {work}, from {start} to {end}.\n\n"
        "Open {link}\n\n{org}\n",
    ),
    "care_ending": (
        "Support for {work} ends on {when}",
        "Hello {name},\n\nThe support that {client} has for {work} ends on {when}. After that day "
        "no new tickets can be raised, except about a danger. Guides and courses go on working."
        "\n\nThe page shows whether another year can be ordered.\n\nOpen {link}\n\n{org}\n",
    ),
    "care_ended": (
        "Support for {work} has ended",
        "Hello {name},\n\nThe support that {client} has for {work} ended on {when}. New tickets "
        "wait until another year is ordered, except about a danger. Open tickets, guides and "
        "courses go on.\n\nOpen {link}\n\n{org}\n",
    ),
    "ticket_new": (
        "New ticket {code}",
        "Hello {name},\n\n{client} raised the ticket {code}. Compare it with the plan.\n\n"
        "Open {link}\n\n{org}\n",
    ),
    "ticket_danger": (
        "Danger reported: ticket {code}",
        "Hello {name},\n\n{client} says that something in the guidance or training could hurt "
        "somebody. Look at the ticket {code} now.\n\nOpen {link}\n\n{org}\n",
    ),
    "ticket_replied": (
        "New message in ticket {code}",
        "Hello {name},\n\n{client} wrote in the ticket {code}.\n\nOpen {link}\n\n{org}\n",
    ),
    "ticket_answer": (
        "News about ticket {code}",
        "Hello {name},\n\nThere is news about the ticket {code}. The page shows it.\n\n"
        "Open {link}\n\n{org}\n",
    ),
    "message_team": (
        "A message for you in {work}",
        "Hello {name},\n\n{by} wrote a message for you in {work}, a project for {client}.\n\n"
        "Read it at {link}\n\n{org}\n",
    ),
    "message_client": (
        "A message about {work}",
        "Hello {name},\n\nThe team wrote a message about {work}.\n\nRead it at {link}\n\n{org}\n",
    ),
    "message_from_client": (
        "{client} wrote about {work}",
        "Hello {name},\n\n{client} wrote a message about {work}.\n\nRead it at {link}\n\n{org}\n",
    ),
    "defect_serious": (
        "{severity} defect {code} in {work}",
        "Hello {name},\n\nThe {severity} defect {code} was found in {work} for {client}. The work "
        "cannot be released before it is fixed and tested again.\n\nOpen {link}\n\n{org}\n",
    ),
    "defect_fixed": (
        "Defect {code} is fixed",
        "Hello {name},\n\nSomebody marked the defect {code} in {work} as fixed. QA tests it again "
        "on the next build.\n\nOpen {link}\n\n{org}\n",
    ),
    "rights_expiring": (
        "Ending soon: rights for {rights}",
        "Hello {name},\n\nThe rights for {rights} end on {when}. Used in: {used}.\n\nRenew them, "
        "or replace the files before that date.\n\nOpen {link}\n\n{org}\n",
    ),
    "rights_expired": (
        "Expired: rights for {rights}",
        "Hello {name},\n\nThe rights for {rights} ended on {when}. Used in: {used}.\n\nNothing "
        "with these files can be published until you renew the rights or replace the files.\n\n"
        "Open {link}\n\n{org}\n",
    ),
    "session_soon": (
        "Soon: {session}",
        "Hello {name},\n\n{session} starts {when}. {place}\n\nOpen {link}\n\n{org}\n",
    ),
}


def _one_line(value: str) -> str:
    return " ".join(value.split())


def queue(
    db: TenantSession,
    *,
    to: str,
    template: str,
    org: Organisation,
    path: str = "/activate",
    **values: object,
) -> None:
    from app.jobs.queue import enqueue

    subject, body = TEMPLATES[template]
    link = f"{get_settings().portal_origin(org.id)}{path}"
    fields = {
        k: _one_line(str(v))
        for k, v in {"org": org.name, "code_org": org.id, "link": link, **values}.items()
    }
    message = MailMessage(
        id=uuid.uuid4(),
        tenant_id=db.tenant_id,
        template=template,
        sealed_message=seal(
            "\n".join([_one_line(to), _one_line(subject.format(**fields)), body.format(**fields)])
        ),
        status="queued",
        created_at=utcnow(),
    )
    db.add(message)
    db.flush()
    enqueue(db, "mail.send", message_id=str(message.id))


def send(db: TenantSession, message_id: uuid.UUID) -> None:
    from app.adapters.mail import send_mail
    from app.services import branding

    message = ops.mail(db, message_id)
    if message is None or message.status == "sent" or message.sealed_message is None:
        return
    to, subject, body = unseal(message.sealed_message).split("\n", 2)
    send_mail(to, subject, body, sender=branding.sender(db), message_id=str(message.id))
    message.status, message.sent_at, message.sealed_message = "sent", utcnow(), None
