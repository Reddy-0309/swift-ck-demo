# Client lifecycle: what the KMS blueprint adds

Source: "Knowledge Management System: Workflow and Architecture", proposed blueprint of 24 December 2026, supplied by
Swift. It covers client work from the first enquiry to yearly maintenance (AMC). This page compares it with what is built
and says what to take from it.

**Status:** P7.1 is specified here and built. **Everything in P7.2 to P8.4 is a proposal**, because it changes approved
decision D-13. No code for it is written before D-14 to D-19 are approved.

## 1. Comparison

| Blueprint | Here today | Verdict |
|---|---|---|
| Users, roles, invitations, two-factor sign-in, deactivation, erasure that keeps the audit trail | Built. Two-factor is always needed for `admin`; other roles by the organisation's setting | Keep. D-19 asks about all staff |
| Separate space, logo and colours for each customer; subdomain | Built | Keep |
| User limit for each customer | Counted, warns at 80% and 100%, never blocks (D-13) | Keep |
| SCORM, video, quizzes, certificates, bulk upload, reminders, reports | Built, with xAPI, cmi5, SSO, SCIM, assignments and surveys, which the blueprint plans for later | Keep |
| Project templates, stages, client review, sign-off, change requests | Built | Keep |
| Tasks: reviewer, priority, start, hours, progress, status, colours, alerts, my tasks, workload | Tasks had an owner, a due date and a tick | **P7.1, built** |
| Task timeline (Gantt), dependencies, timesheets, task attachments | Missing. Builds hold a deliverable's files | P8.4 |
| Enquiry, NDA, quotation, purchase order, and the rule that no project starts without them | Missing | P7.2 to P7.4, proposed |
| GST invoice, payments, TDS, ageing | Missing, and excluded by D-13 | P8.1, proposed |
| Maintenance contract, renewals, support tickets | Missing | P8.2, proposed |
| Test runs, defects with severity, retest | Partly: release checklist with evidence, pinned comments, sign-off tied to the build | P8.3, proposed |
| Test address of an application, not only a course | Missing: a build is a storyboard, PDF, video, package, course or guide | P8.3, proposed |
| Project messages, meeting notes | Missing. Comments and change requests exist | P8.4, proposed |
| Internal knowledge base: storyboards, code notes, lessons learned | Partly: guides and the asset registry. No search across finished work | P8.4, proposed |

## 2. What not to take

| Blueprint suggests | Why it stays as it is |
|---|---|
| Node.js (NestJS), Java or .NET; Keycloak; Redis; WebSockets | The same needs are met by FastAPI, the built-in sign-in and the queue in PostgreSQL, with tests. A change buys nothing |
| The LMS as a separate application | Its own reason is to sell it alone. Clients already see only their own part of one application, and the link from course to approved guide needs both |
| A maintenance contract that stops service when unpaid | A lapsed contract may pause new tickets. It never stops a worker's safety guidance or a learner (D-13) |
| Fixed AMC rates of 12%, 18% and 22% | The blueprint calls them placeholders. Rates are settings without a default |

## 3. P7.1 Task tracking (built)

A task has an owner, a reviewer, a priority, start and due dates, estimated hours, progress and a state. One label says how
it stands. The first rule that fits wins:

| Order | Label | Colour | Rule |
|---|---|---|---|
| 1 | Completed | green | Finished, and approved by its reviewer if it has one |
| 2 | Overdue | red | The due date has passed |
| 3 | In review, or in rework | purple | Waiting for the reviewer, or sent back |
| 4 | At risk | amber | On hold, or due within two **working** days of the project |
| 5 | In progress | blue | Started |
| 6 | Not started | grey | Everything else |

- The label is always written out. The colour only helps to scan.
- The blueprint counts two calendar days. Working days are used because a task due on Monday is at risk on Thursday.
- A task with a reviewer is finished only by that reviewer, who is never its owner. The service and a constraint both check it.
  Sending it back needs a reason. A new owner takes a task out of review.
- A task without a reviewer is ticked off as before, so templates and running projects keep working.
- Project progress is finished hours divided by estimated hours. Tasks without an estimate are counted beside it, and
  without any estimate no percentage is shown.
- "Tasks" lists open work of the client that is open, by person. Project managers also see the workload.
- The owner gets a message two working days before the due date. When it has passed, the owner and the project manager do.
  Each goes out once; a new due date or owner starts again.

## 4. Proposal: P7.2 to P8.4

| Slice | Accept |
|---|---|
| **P7.2 Enquiry and NDA** | Sales registers an enquiry in Swift's own organisation; it becomes a client only when an admin approves it. NDA from a versioned template, accepted by one named person on each side, stored with its hash |
| **P7.3 Quotation and purchase order** | Lines, milestones, payment terms and AMC rate; numbered and immutable once sent; accepted by the client. The PO is checked against the quotation by finance, who did not write the quotation |
| **P7.4 Start gate** | A project cannot leave its first stage before the NDA is signed and the PO verified. An admin may override with a reason, which is audited. Projects that exist already are not stopped |
| **P8.1 Invoices** | GST invoice from a milestone or AMC period of a verified PO, consecutive numbers, CGST and SGST or IGST by billing state, payments with TDS, ageing at 30, 60 and 90 days, accounting export |
| **P8.2 Maintenance and tickets** | Contract starts when the warranty ends; reminders at 60, 30 and 7 days; ticket checked against the plan; work outside it becomes a billable change request |
| **P8.3 Test runs and defects** | Checklist by build, defect with severity and picture, linked to a task, retested on a new build; no open critical or major defect at release; test address for an application |
| **P8.4 Working together** | Project messages, meeting notes, timeline, dependencies, timesheets, attachments, search across finished work and lessons learned |

Two new Swift roles come with it: `sales` (enquiries, NDAs, quotations) and `finance` (purchase orders, invoices, payments).
Nobody holds both sides of an approval by default, as in PRD §8. Client administrators sign the NDA and place the PO.

## 5. Decisions to approve

| ID | Question | Proposed answer |
|---|---|---|
| **D-14** | May the platform hold prices, taxes and invoice numbers? This replaces part of D-13 | Yes, for Swift's own contracts with clients. Still no online payment, and unpaid work never stops a worker or learner |
| **D-15** | Is the management side sold too? | No. Only Swift uses it; clients see their own papers |
| **D-16** | How is an NDA signed? | First release: acceptance in the platform by a signed-in, named person with a second factor, with time and document hash. A provider such as Zoho Sign or DocuSign can follow. **A lawyer must confirm that this is enough** |
| **D-17** | Tax rates, SAC codes, e-invoicing? | Settings without defaults. No invoice can be issued before finance fills them in. **A chartered accountant must confirm them** |
| **D-18** | Which accounting software gets the export, and how is the LMS priced? | Swift decides. Until then a plain CSV |
| **D-19** | Two-factor sign-in for all Swift staff and client administrators, not only `admin`? | Yes, with a notice period, because it stops people who have no authenticator |
