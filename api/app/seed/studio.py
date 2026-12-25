"""A demonstration project in the middle of its work, made with the services that people use.

The storyboard and the comments were written for this demo. No client's work is in here.
"""

from __future__ import annotations

import uuid
from datetime import timedelta
from typing import Any

from app.core.capabilities import capabilities
from app.core.db import TenantSession
from app.core.principal import Principal
from app.core.security import utcnow
from app.models import Project, ProjectMessage, TestCase
from app.repositories import identity, rows
from app.repositories import knowledge as sources
from app.schemas import assets, knowledge, quality, workbench
from app.schemas import localisation as z
from app.schemas import studio as s
from app.schemas import together as t
from app.seed.knowledge import person
from app.services.knowledge import media
from app.services.studio import (
    builds,
    changes,
    defects,
    lessons,
    library,
    localisation,
    messages,
    projects,
    start,
    tasks,
    testing,
)
from app.services.studio import hours as timesheets
from app.services.studio import workbench as bench

ANSWERS: dict[str, Any] = {
    "title": "Damaged parcels: see it, show it, say it",
    "goal": "Every damaged parcel is photographed before it is moved.",
    "audience": "Delivery associates in their first month, and their hub supervisors",
    "devices": ["phone"], "languages": ["en", "hi", "kn"], "format": "microlearning",
    "tool": "platform", "timezone": "Asia/Kolkata", "workdays": [1, 2, 3, 4, 5, 6],
    "deliverables": [{"title": "Three short units"}, {"title": "Pocket guide", "kind": "guide"}],
}  # fmt: skip
VOICE = "Record the test voice-over"
SCENES = [
    {
        "title": "The torn tape", "screen": "What do you notice first?",
        "visual": "A parcel on the dock. The tape on one edge is open.",
        "narration": "Your first parcel of the day. Look at it before you touch it.",
    },
    {
        "title": "Show it", "screen": "Photo first. Then move it.",
        "visual": "A phone takes three photos: the label, the damage, the whole parcel.",
        "narration": "Take three photos. The label, the damage, and the whole parcel.",
    },
    {
        "title": "Say it", "screen": "Report code D-14",
        "visual": "The report form in the app, filled in line by line.",
        "narration": "Choose code D 14 and send the report before you ride.",
    },
]  # fmt: skip
#: The Hindi texts are drafts by the demo's own author. No native speaker has reviewed them.
STRINGS = """key,context,text
unit1.title,Title of unit 1,The torn tape
unit1.ask,Question on the screen,What do you notice first?
unit2.rule,Rule on the screen,Photo first. Then move it.
unit3.code,Text on the screen,Choose code D-14 and send the report.
unit3.warning,Warning,Warning: do not lift more than 25 kg alone.
"""
DRAFTS = {
    "unit1.title": "फटी हुई टेप",
    "unit1.ask": "आपको सबसे पहले क्या दिखता है?",
    "unit3.code": "कोड D-14 चुनें और रिपोर्ट भेजें।",
}


def _client(db: TenantSession, login: str) -> Principal:
    user = identity.user_by_login(db, login)
    assert user is not None
    return Principal(
        user_id=user.id, actor_ref=str(user.actor_ref), display_name=user.display_name,
        home_tenant=db.tenant_id, tenant_id=db.tenant_id, session_id=uuid.uuid4(),
        roles=tuple(user.roles), caps=capabilities(user.roles), authenticated_at=utcnow(),
        synthetic=True,
    )  # fmt: skip


def load(db: TenantSession) -> int:
    """Add the project, unless this organisation has one already."""
    if db.tenant_id != "logistics":
        return 0
    pm, designer = person(db, "pm"), person(db, "designer")
    if found := rows.every(db, Project, 200):
        # Demo data from before one of these parts existed gets it here.
        ours = [x for x in found if x.title == ANSWERS["title"] and x.state == "active"]
        new = 0
        if ours and not _has_tasks(db, pm, ours[0].id):
            _tasks(db, pm, designer, ours[0].id)
            new = 1
        if ours and not rows.every(db, TestCase, 1):
            _application(db, pm, designer, ours[0].id)
            new = 1
        if ours and not rows.every(db, ProjectMessage, 1):
            _together(db, pm, designer, ours[0].id)
            new = 1
        return new
    project_id = _project(db, pm)
    _review(db, pm, designer, project_id)
    _tasks(db, pm, designer, project_id)
    _application(db, pm, designer, project_id)
    _together(db, pm, designer, project_id)
    _change(db, pm, project_id)
    _strings(db, designer)
    _assets(db)
    source = next(
        x for x in sources.sources(db) if x.document_key == "SOP-DL-014" and not x.superseded_by
    )
    bench.start(db, designer, workbench.ConversionNew(source_id=source.id))
    return 1


def _brief(db: TenantSession, pm: Principal, **answers: Any) -> tuple[uuid.UUID, int]:
    brief = projects.start_brief(db, pm)
    db.flush()
    body = s.BriefSave.model_validate({"answers": answers, "row_version": 1})
    saved = projects.save_brief(db, brief, body)
    return brief, saved.row_version


def _project(db: TenantSession, pm: Principal) -> uuid.UUID:
    _brief(db, pm, title="Loading a van safely", goal="No back injuries at the dock.")
    launch = (utcnow() + timedelta(days=40)).date().isoformat()
    brief, version = _brief(db, pm, **ANSWERS, launch_on=launch)
    made = projects.create(db, pm, brief, version)
    db.flush()
    # The start gate wants the order that finance checked.
    [order] = start.orders_to_choose(db)
    body = s.OrderLink(order_id=order.id, row_version=projects.get(db, made).row_version)
    projects.link_order(db, pm, made, body)
    return made


def _review(db: TenantSession, pm: Principal, designer: Principal, project_id: uuid.UUID) -> None:
    now = projects.shown(db, pm, project_id)
    item, story = now.deliverables[0], now.stages[1]
    for task in item.tasks:
        if task.stage_id in (item.stage_id, story.id):
            tasks.tick(db, designer, task.id, True)
    db.flush()
    move = s.Move(stage_id=story.id, row_version=item.row_version)
    projects.move(db, pm, item.id, move)
    body = {
        "kind": "storyboard", "scenes": SCENES,
        "note": "Please look at the three photos in scene 2.",
        "internal_note": "The report code comes from the client's current procedure.",
    }  # fmt: skip
    build = builds.add(db, designer, item.id, s.BuildNew.model_validate(body))
    builds.share(db, pm, build)
    db.flush()
    keys = [x.key for x in builds.for_staff(db, pm, build).scenes]
    ask = {
        "category": "content", "anchor": {"scene": keys[1]},
        "body": "Our people often have only one hand free. Is one photo enough?",
    }  # fmt: skip
    pin = builds.add_pin(db, _client(db, "reviewer"), build, s.PinNew.model_validate(ask))
    db.flush()
    said = s.StaffReplyNew(body="We will ask your hub team and answer here.")
    builds.reply(db, pm, pin, said)
    note = {
        "category": "language", "anchor": {"scene": keys[2]}, "internal": True,
        "owner_ref": designer.actor_ref, "body": "Say “D fourteen” in the recording.",
    }  # fmt: skip
    builds.add_pin(db, pm, build, s.StaffPinNew.model_validate(note))


def _change(db: TenantSession, pm: Principal, project_id: uuid.UUID) -> None:
    body = "Drivers without the app need the three rules on paper."
    ask = s.ChangeNew(title="Add a poster for the hub wall", body=body)
    change = changes.ask(db, _client(db, "reviewer"), project_id, ask)
    db.flush()
    cost = s.Estimate(
        billing="billable", hours=6, days=2, row_version=1,
        note="One A3 poster in three languages, ready to print.",
    )  # fmt: skip
    changes.estimate(db, pm, change, cost)


def _has_tasks(db: TenantSession, pm: Principal, project_id: uuid.UUID) -> bool:
    item = projects.shown(db, pm, project_id).deliverables[0]
    return any(x.title == VOICE for x in item.tasks)


def _tasks(db: TenantSession, pm: Principal, designer: Principal, project_id: uuid.UUID) -> None:
    """One open task for every status."""
    media, today = person(db, "media"), utcnow().date()
    now = projects.shown(db, pm, project_id)
    item = now.deliverables[0]
    for title, owner, reviewer, days, hours, priority, steps in (
        ("Draw the three photo examples", media, designer, 9, 8, "normal", ("start",)),
        ("Write the hub supervisor's page", designer, pm, 12, 6, "normal", ("start", "send")),
        ("Shorten the narration of scene 2", designer, pm, 1, 2, "high", ("start",)),
        (VOICE, media, pm, -2, 3, "urgent", ()),
        ("Order the A3 poster paper", pm, None, 20, 1, "low", ()),
    ):
        body = s.TaskIn(
            title=title, stage_id=item.stage_id, required=False, owner_ref=owner.actor_ref,
            reviewer_ref=reviewer.actor_ref if reviewer else None, hours=hours,
            due_on=today + timedelta(days=days), priority=priority,
        )  # fmt: skip
        task = tasks.add(db, pm, item.id, body)
        for version, step in enumerate(steps, start=1):
            db.flush()
            move = s.TaskMove.model_validate({"step": step, "progress": 60, "row_version": version})
            tasks.step(db, owner, task, move)
    db.flush()


def _application(
    db: TenantSession, pm: Principal, designer: Principal, project_id: uuid.UUID
) -> None:
    """Version 1.0.0 failed one test. The fix is in 1.1.0, which nobody has tested yet."""
    qa = person(db, "qa")
    new = s.DeliverableIn(title="Parcel report app", kind="application")
    item = projects.add_deliverable(db, pm, project_id, new)
    db.flush()

    def version(number: str, note: str) -> uuid.UUID:
        body = {
            "kind": "app", "address": "https://parcels.example.com/test", "version": number,
            "note": note,
        }  # fmt: skip
        build = builds.add(db, designer, item, s.BuildNew.model_validate(body))
        db.flush()
        return build

    first = version("1.0.0", "All three steps of the report work.")
    cases = [
        testing.add_case(db, qa, item, quality.CaseIn(title=title, steps=steps, expected=then))
        for title, steps, then in (
            ("Send a report with three photos", "1. Open the form\n2. Take three photos\n3. Send",
             "The app shows the number of the report."),
            ("Send a report without a connection", "1. Switch the connection off\n2. Send a report",
             "The app keeps the report and sends it later."),
            ("Use the app with a screen reader", "Fill in the form with TalkBack only.",
             "Every field and every button says what it is for."),
        )
    ]  # fmt: skip
    db.flush()
    run = testing.start(db, qa, first, quality.RunIn(device="Low-cost Android phone, Chrome"))
    db.flush()
    lost = quality.DefectNew(
        title="A report is lost without a connection", severity="major",
        body="Send a report while the connection is off. It is not in the list afterwards."
        " It should stay there and go out later.",
    )  # fmt: skip
    for case in (cases[0], cases[2]):
        testing.record(db, qa, run, case, quality.ResultIn(outcome="passed"))
    failed = quality.ResultIn(outcome="failed", note="The report is gone.", defect=lost)
    testing.record(db, qa, run, cases[1], failed)
    db.flush()
    testing.finish(db, qa, run)
    small = quality.DefectNew(
        title="“Send” wraps onto two lines in Kannada", severity="trivial",
        body="On a screen of 320 px the button needs two lines.",
    )  # fmt: skip
    defects.report(db, qa, first, small)
    db.flush()
    [major] = [x for x in testing.overview(db, qa, item).defects if x.severity == "major"]
    fixed = quality.DefectStep(
        step="fixed", note="The report now waits on the phone.",
        row_version=defects.shown(db, designer, major.id).row_version,
    )  # fmt: skip
    defects.step(db, designer, major.id, fixed)
    db.flush()
    version("1.1.0", "Reports wait on the phone until there is a connection.")


def _together(db: TenantSession, pm: Principal, designer: Principal, project_id: uuid.UUID) -> None:
    """Messages, notes of a meeting, a task that waits, hours, and a lesson to check."""
    media, qa, today = person(db, "media"), person(db, "qa"), utcnow().date()
    item = projects.shown(db, pm, project_id).deliverables[0]
    tell = [designer.actor_ref]
    for who, audience, text, told in (
        (pm, "team", "The client wants the photo rule first. Please move it in scene 1.", tell),
        (designer, "team", "Done. The narration of scene 1 is shorter now.", []),
        (pm, "client", "The storyboard is ready. Please comment on it by Friday.", []),
    ):
        body = t.MessageIn.model_validate({"audience": audience, "text": text, "tell": told})
        messages.write(db, who, project_id, body)
    messages.write_as_client(
        db, _client(db, "reviewer"), project_id, "Thank you. The hub supervisors will read it too."
    )
    first = t.MeetingIn(
        title="Kick-off", held_on=today - timedelta(days=12),
        present="Hub operations, project manager, designer",
        notes="The three rules come first.\nThe course has to work on a small phone."
        "\nThe client sends photos of a real dock.",
    )  # fmt: skip
    note = messages.add_meeting(db, pm, project_id, first)
    review = t.MeetingIn(
        title="Voice-over", held_on=today - timedelta(days=2), present="Designer, media",
        notes="One voice for all three languages.\nWe record scene 2 again when the text is final.",
    )  # fmt: skip
    messages.add_meeting(db, designer, project_id, review)
    db.flush()
    messages.share_meeting(db, pm, note, 1)

    ask = t.MeetingTask(
        title="Put the dock photos into scene 1", stage_id=item.stage_id, required=False,
        owner_ref=media.actor_ref, starts_on=today + timedelta(days=1),
        due_on=today + timedelta(days=6), hours=5, deliverable_id=item.id,
    )  # fmt: skip
    messages.add_task(db, pm, note, ask)
    db.flush()
    known = {x.title: x for x in projects.shown(db, pm, project_id).deliverables[0].tasks}
    voice, scene = known[VOICE], known["Shorten the narration of scene 2"]
    needs = t.NeedsIn(needs=[scene.id], row_version=voice.row_version)
    tasks.set_needs(db, pm, voice.id, needs)
    for who, back, count, task, said in (
        (designer, 1, 1.5, scene.id, "First version"),
        (designer, 2, 3, known["Write the hub supervisor's page"].id, ""),
        (media, 1, 4, known["Draw the three photo examples"].id, "Two of three"),
        (media, 2, 0.75, None, "Meeting about the voice"),
    ):
        entry = t.HoursIn(day=today - timedelta(days=back), hours=count, task_id=task, note=said)
        timesheets.add(db, who, project_id, entry)
    lesson = t.LessonIn(
        title="Ask for photos of the real place first",
        happened="We drew the dock from a description, and three pictures had to be drawn again.",
        advice="Ask for photos of the real place before the storyboard starts.",
    )
    lessons.add(db, designer, project_id, lesson)
    shown = t.LessonIn(
        title="Read the narration aloud before recording",
        happened="Two sentences were too long to say in one breath, so we recorded them twice.",
        advice="Read every scene aloud once. Split a sentence that needs a second breath.",
    )
    copy = lessons.add(db, designer, project_id, shown)
    db.flush()
    checked = t.LessonShare(nothing_of_the_client=True, row_version=1)
    lessons.share(db, qa, copy, checked)


def _strings(db: TenantSession, designer: Principal) -> None:
    for word, translation in (("D-14", "D-14"), ("hub", "हब")):
        term = z.TermIn(source_language="en", language="hi", term=word, translation=translation)
        made = localisation.save_term(db, designer, None, term)
        db.flush()
        lock = z.TermLock(locked=True, row_version=1)
        localisation.lock_term(db, person(db, "bilingual"), made, lock)
    table = localisation.create(
        db, designer,
        z.TableNew(
            title="Damaged parcels: texts on the screen", kind="manual", source_language="en",
            languages=["hi", "kn"], csv=STRINGS,
        ),
    )  # fmt: skip
    db.flush()
    for x in localisation.shown(db, designer, table, "hi").strings:
        if text := DRAFTS.get(x.key):
            localisation.save(db, designer, x.id, "hi", z.StringSave(text=text))
    db.flush()
    localisation.submit(db, designer, table, "hi", z.StringPick())


def _assets(db: TenantSession) -> None:
    producer = person(db, "media")
    soon = utcnow() + timedelta(days=20)
    made = [
        knowledge.RightsNew(
            kind="own_work", title="Brand kit of Navdhara (demo)", holder="Swift (demo)",
            licence="Made for this demo.",
        ),
        knowledge.RightsNew(
            kind="voice_release", title="Voice of the narrator (demo)", holder="A. Speaker (demo)",
            licence="May be used in training for Navdhara for two years.", expires_at=soon,
        ),
    ]  # fmt: skip
    kit, _ = (media.record_rights(db, producer, **x.model_dump()) for x in made)
    db.flush()
    body = {
        "title": "Navdhara brand kit (demo)", "kind": "brand_kit", "rights_id": kit.id,
        "note": "Plain language, short sentences. No pictures of real drivers.",
        "colours": [{"name": "Navdhara blue", "value": "#1F4E79", "use": "Headings and buttons"},
                    {"name": "Dock yellow", "value": "#F2B705", "use": "Warnings, with an icon"}],
    }  # fmt: skip
    library.add(db, producer, assets.AssetNew.model_validate(body))
