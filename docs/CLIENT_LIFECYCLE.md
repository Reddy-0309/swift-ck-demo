# Client lifecycle: what the KMS blueprint adds

Source: "Knowledge Management System: Workflow and Architecture", proposed blueprint of 24 December 2026, supplied by
Swift. It covers client work from the first enquiry to yearly maintenance (AMC). This page compares it with what is built
and says what to take from it.

**Status:** D-14 to D-19 were approved as proposed on 25 December 2026. Phase 7 (P7.1 to P7.4) was approved on the same
day. P8.1 to P8.4 are built and wait for review. A lawyer still has to confirm D-16, and a chartered accountant D-17.

## 1. Comparison

| Blueprint | Here today | Verdict |
|---|---|---|
| Users, roles, invitations, two-factor sign-in, deactivation, erasure that keeps the audit trail | Built. Two-factor is always needed for `admin`; other roles by the organisation's setting | All Swift staff and client administrators after a notice period (D-19), **built in P7.2** |
| Separate space, logo and colours for each customer; subdomain | Built | Keep |
| User limit for each customer | Counted, warns at 80% and 100%, never blocks (D-13) | Keep |
| SCORM, video, quizzes, certificates, bulk upload, reminders, reports | Built, with xAPI, cmi5, SSO, SCIM, assignments and surveys, which the blueprint plans for later | Keep |
| Project templates, stages, client review, sign-off, change requests | Built | Keep |
| Tasks: reviewer, priority, start, hours, progress, status, colours, alerts, my tasks, workload | Tasks had an owner, a due date and a tick | **P7.1, built** |
| Task timeline (Gantt), dependencies, timesheets, task attachments | Missing before. Builds hold a deliverable's files | **P8.4, built** |
| Enquiry, new client, NDA | Missing before | **P7.2, built** |
| Quotation, purchase order | Missing before | **P7.3, built** |
| The rule that no project starts without them | Missing before | **P7.4, built** |
| GST invoice, payments, TDS, ageing | Missing, and excluded by D-13 until D-14 | **P8.1, built** |
| Maintenance contract, renewals, support tickets | Missing before | **P8.2, built** |
| Test runs, defects with severity, retest | Partly: release checklist with evidence, pinned comments, sign-off tied to the build | **P8.3, built** |
| Test address of an application, not only a course | Missing before | **P8.3, built** |
| Project messages, meeting notes | Missing before. Comments and change requests existed | **P8.4, built** |
| Internal knowledge base: storyboards, code notes, lessons learned | Partly: guides and the asset registry. No search across finished work | **P8.4, built** |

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

## 4. P7.2 Enquiry and NDA (built)

**Enquiries** live in Swift's own organisation. No client can see them.

- An enquiry is open, waiting for approval, a client, or lost. Sales registers it and proposes a client code. An administrator
  approves, which creates the client and assigns both people to it, or sends it back with a reason.
- Nobody approves a client they proposed. The service and a constraint both check it.
- A closed enquiry is deleted three years after it closed. The period can be shortened under Privacy.

**The wording of the NDA** has versions. It holds the blanks `{{client}}`, `{{address}}` and `{{date}}` and no others. Whoever wrote a
version cannot approve it. An approved version never changes, and new agreements use the newest one. The product ships no
legal text; the demo holds a sample that says so.

**An agreement** belongs to a client and is kept in full, with the SHA-256 of its text.

- Sales sees the finished text before it goes out. After that nobody can change it, not even the service: its database role has
  no right to.
- One person signs for each side: a client administrator, and a Swift administrator who did not send it. Each needs an
  authenticator, a recent sign-in, and the fingerprint of the text on their screen.
- It counts only when both have signed. A trigger refuses it otherwise. One agreement at a time can wait for signatures.
- Until then sales can cancel it. A signed agreement stays as it is.

**Second factor (D-19).** Swift staff and client administrators have 14 days from their first sign-in after this release. A notice
shows the date. After it, sign-in leads to setting up an authenticator. In demo organisations outside production this does not
apply, because their accounts are shared.

## 5. P7.3 Quotation and purchase order (built)

Both belong to the client. Amounts are whole paise and exclude GST, which the invoice adds (section 7).

**A quotation** has a scope, items, payments in steps that add up to 100%, days to pay, a last day, warranty days and an optional
yearly maintenance rate, which has no default.

- An item is rounded to the paisa, half up. The last payment takes what rounding leaves, so the steps add up to the total.
- A draft belongs to Swift. The client sees nothing of it.
- Sending gives it a number (`ACME-Q0001`) and a SHA-256. After that a trigger lets through the answer and nothing else. A changed
  offer is a copy with its own number.
- A client administrator accepts it with a recent sign-in and the fingerprint of what is on the screen, or declines it with a
  reason. After its last day it cannot be accepted. Sales can withdraw it until there is an answer.

**A purchase order** is placed by a client administrator for an accepted quotation: their number, date, amount and, if they
like, the document.

- One order counts for each quotation, and the client uses an order number once. An order that was sent back does not count.
- `finance` confirms it or sends it back with a reason. The amount must equal the quotation to the paisa.
- Whoever wrote or sent the quotation cannot check its order, whatever roles they hold. The service and a trigger both check it.
- A checked order never changes.

## 6. P7.4 Start gate (built)

A new project can be planned at once, and work on its first stage can begin. No deliverable goes further until

1. an agreement with this client is signed by both sides, and
2. the project manager has linked a purchase order that finance has checked.

- The project page lists what is missing. The project manager picks from the checked orders of the client and sees their number and
  title, not the price. One order may cover several projects.
- Changing the order of the stages is no way around it.
- An administrator can let work go on without the papers, with a recent sign-in and a reason. The reason and the name stay in the
  project's history and cannot be changed. The audit trail records what was missing.
- Projects that existed before migration 0026 are exempt. A trigger refuses the exemption for any other project.

## 7. P8.1 Invoices (built)

**Billing settings** belong to Swift: legal name, address, GSTIN, start of the numbers, service code (SAC) and GST rate for project work and
for maintenance, bank account, signatory.

- Nothing has a default. Until a version is approved, nobody can issue an invoice (D-17).
- `finance` writes a version and an administrator approves it with a recent sign-in, because a changed bank account sends the money
  elsewhere. An approved version never changes.
- `finance` also fills in whom the invoices of each client are made out to: legal name, address, state, and a GSTIN if there is one. The check
  letter of a GSTIN must be right, and its state must be the state of the client.

**An invoice** belongs to the client and to one checked order. It is for one payment step, or for one year of maintenance.

- `finance` looks at the finished paper and issues exactly that. If a detail changed in between, they look again.
- Swift and the client in the same state: CGST and SGST (UTGST in a union territory without a legislature), each half of the rate.
  Different states: IGST. Each is rounded to the paisa, half up.
- Numbers run without gaps through all clients and start again on 1 April: `SSP/26-27/00001`. The date is today in India, so dates and
  numbers run in the same order.
- A year of maintenance can be invoiced once the client has ordered it (section 8), with the period and price of that order.
- A step has one valid invoice. An issued invoice never changes, also not when the settings do.
- A mistake is corrected with a credit note for the whole invoice, with its own numbers (`SSP-C/26-27/0001`), a reason and a recent
  sign-in. After that the step can be invoiced again.
- The worker makes a tagged PDF. Client administrators get a mail, and see and download their own invoices.

**Payments** have a date, the amount received, the TDS that the client kept back, and the bank's reference. Together they never exceed the
invoice, and TDS never exceeds the amount before GST. A wrong line is struck out with a reason and stays visible to Swift.

**What is owed** is shown by client: not due, 1 to 30, 31 to 60, 61 to 90 and over 90 days after the last day to pay. An unpaid invoice stops
nothing. **The accounting file** is a CSV with all invoices, credit notes and payments of a month. Both hold every client, also those that the
person may not open, because a tax return has to be complete. They show only Swift's own papers.

**Not covered**, and a chartered accountant has to say whether Swift needs it: the government's e-invoice number (IRN) and QR code,
digital signatures, supplies abroad or to a special economic zone, reverse charge, discounts, rounding to a rupee, partial credit notes, advance
receipts, and payments that cannot be matched.

## 8. P8.2 Maintenance and tickets (built)

**Cover.** The project manager records on which day the work of a checked order was delivered. The warranty of the quotation runs from there: 90 days
after delivery on 1 March end on 30 May. The day can be corrected until the client has ordered a year of maintenance.

- The quotation says what a year costs (a share of the total) and, since P8.2, how many hours of small changes it includes. The hours have no
  default other than none.
- Maintenance is ordered year by year by a client administrator with a recent sign-in, from the day of delivery on. Nothing renews by itself.
- The first year starts on the day after the warranty, the next one on the day after the year before. Ordered too late, a year starts on the day of the
  order: nobody pays for days without cover. Only one year can wait for its start.
- 60, 30 and 7 days before the cover ends, and when it has ended, client administrators and the assigned sales and project managers get a mail,
  unless a next year is ordered.

**Tickets.** Client administrators and learning leads raise them, or Swift does it for them after a call. A ticket is a fault, a question, a change or a danger.

| | Warranty | Maintenance | No cover |
|---|---|---|---|
| Danger: guidance or training that could hurt somebody | Included | Included | Included |
| Fault, question | Included | Included | Cannot be raised |
| Change | Outside | Included while hours of that year are left | Cannot be raised |

- The project manager says what kind it really is and, for a change, estimates the hours. The platform then compares it with the plan. Nobody can
  overrule the result. What counts is the cover on the day the ticket was raised.
- Work outside the plan becomes a billable change request in one of the client's active projects, with hours and days. The client's reviewer accepts or
  declines it, as always. A ticket that is inside the plan cannot be turned into a bill.
- Cover that has ended pauses new tickets, except dangers. Open tickets go on. It stops no guide, no course and no worker. An unpaid invoice
  pauses nothing.
- Messages are for both sides. Notes are for Swift only and are missing from what the client's screens receive. An answer within 14 days opens a
  solved ticket again.

**Not covered:** promised response times, pictures and files on a ticket (P8.3 brings pictures for defects), tickets by e-mail, prices for the hours outside the plan
(a quotation has them), and giving back money for a year that ends early.

## 9. P8.3 Test runs and defects (built)

Only Swift sees this. The client goes on writing comments on shared builds.

**Test address of an application.** A deliverable can be an application. Its build is a test address and a version number. The address starts with
`https://` and holds no sign-in data, no question mark and no anchor, because everybody who reviews the build reads it. The platform shows the link and
never opens it itself. The fingerprint covers the address and the version, not what runs there: Swift promises to keep that version at that address.
Whoever adds the build names the others who made it, so that none of them can check their own work.

**Test cases** belong to a deliverable: title, steps, expected result. QA writes them. A result keeps the words that were tested. If a case is
changed later, its old results no longer count.

**Test runs.** QA starts a run on the newest build and says on which device and browser. Every case gets a result: passed, failed or blocked. Failed and
blocked need a note, and failed needs a defect, new or known. A finished run never changes. Nobody runs tests on a build that they made.

**Defects.** Everybody in the project team can report one on a build, with a severity and up to five pictures.

| Severity | Meaning | At release |
|---|---|---|
| Critical | Somebody could be hurt, data could be lost, or it cannot be used at all | Blocks |
| Major | An important part does not work and there is no way around it | Blocks |
| Minor | It works, with a detour or a flaw | Is listed |
| Trivial | Looks or wording | Is listed |

- Open, fixed, closed. Somebody from the team marks it as fixed. QA tests it again on a build that is newer than the one where it was last seen: it is
  closed, or open again. The person who fixed it, and those who made that build, cannot close it.
- QA can also say with a reason that it is not a defect. Lowering a severity needs QA and a reason too, and in both cases nobody who made the newest
  build. Everybody in the team can raise a severity or open a defect again.
- The project manager can turn a defect into a task in the current stage, with an owner and a date.
- The project manager gets a mail about a critical or major defect, and whoever reported a defect when it is fixed.

**Release.** The checklist has two more lines that the system fills in itself. *Defects*: no critical or major defect is open or waits for its
retest. *Tests*: every case has a result on this build, and none is blocked. An application needs test cases; for everything else they are optional. A
serious defect that is found after the sign-off stops the deliverable from moving on and its course or guide from being published.

**Not covered:** automatic tests, load tests, a client's view of defects, defects without a build, and proof of what runs at a test address.

## 10. P8.4 Working together (built)

Everything here belongs to one project of one client. The project team sees it. The client sees only what is said to be for the client.

**Messages.** Every message is for the team or for the client. That is chosen before writing, shown in words, and never changes. A message cannot be
changed or removed. The writer can name up to ten people of the team who get a mail; the client's reviewers get one about a message for them, and the
project manager about a message from the client. The mail says that there is a message, never what it says. A closed project can still be written about.

**Meeting notes** have a title, a day, the people who were there and what was decided. The writer or the project manager can change them, and can
share them with the client. After that they stay as they are, and a correction is a new note. The project manager turns a decision into a task
from the note. The note lists its tasks, and the client does not see them.

**Dependencies.** A task can wait for other tasks of the same project. While one of them is open, it cannot be started, sent for review or finished; it
can only be put on hold. A circle is refused. Opening an earlier task again does not open the later ones. The project manager sets the dependencies, and
each change is in the project's history.

**Timeline.** Bars from start to due date for every task with a due date, grouped by deliverable, with today as a line. A task without a start date is a point.
Tasks that are planned to start before the task they wait for is due are marked in words. The same facts are in a table below, so nobody needs the
picture. Tasks without a due date are listed.

**Files on tasks.** PDF, Office files and pictures up to 50 MB, through the checked upload (SECURITY §6). They are always downloaded and never opened inside
the platform. Whoever added a file, or the project manager, can take it off the task. The client never sees them.

**Hours.** Everybody in the team writes their own hours, on a task or on the project, for today or up to 31 days back, with at most 24 hours a day. Nobody writes
or changes the hours of somebody else, not even the project manager. The project manager sees everybody's hours beside the estimates, closes the hours up
to a day, and downloads them as CSV. Closed hours never change; the day can be moved back, and both are in the audit trail. Hours serve planning. They
are not pay, not an invoice, and not a measure of a person.

**Lessons learned.** Anybody in the team writes what happened and what to do next time. Only the writer changes it, until it was copied. A lesson stays with its client,
because the NDA covers it. Another person with `project.manage` or `qa.signoff` can copy it into Swift's own collection after confirming that nothing in it
points to the client. The platform refuses a text with the client's name, the project's title or its number. The copy does not say where it comes from. It
can be withdrawn there.

**Past work.** One search over the finished deliverables of this client (titles, storyboards, notes on builds, closed defects), its meeting notes and its
lessons, and over Swift's own collection. It finds parts of words, in every language, and every word must occur. The work of other clients is never searched.

**Not covered:** chat in real time, read receipts, messages by e-mail, moving bars with the mouse, a critical path, hours of one person across clients in one
view, pay or billing from hours, files on messages, search inside uploaded files, and ranking by relevance.

`sales` exists since P7.2 (enquiries, NDAs, quotations) and `finance` since P7.3 (purchase orders, and since P8.1 invoices and payments).
Nobody holds both sides of an approval by default, as in PRD §8. Client administrators sign the NDA and place the PO.

## 11. Decisions, approved as proposed

| ID | Question | Answer |
|---|---|---|
| **D-14** | May the platform hold prices, taxes and invoice numbers? This replaces part of D-13 | Yes, for Swift's own contracts with clients. Still no online payment, and unpaid work never stops a worker or learner |
| **D-15** | Is the management side sold too? | No. Only Swift uses it; clients see their own papers |
| **D-16** | How is an NDA signed? | First release: acceptance in the platform by a signed-in, named person with a second factor, with time and document hash. A provider such as Zoho Sign or DocuSign can follow. **A lawyer must confirm that this is enough** |
| **D-17** | Tax rates, SAC codes, e-invoicing? | Settings without defaults. No invoice can be issued before finance fills them in. **A chartered accountant must confirm them** |
| **D-18** | Which accounting software gets the export, and how is the LMS priced? | Swift decides. Until then a plain CSV |
| **D-19** | Two-factor sign-in for all Swift staff and client administrators, not only `admin`? | Yes, with a notice period, because it stops people who have no authenticator |
