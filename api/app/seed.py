"""Synthetic demonstration data, created through the real governed workflow.

Everything here is fictional: organisations, procedures, codes and people. Kannada text
is a demonstration draft and still needs review by a qualified native-speaker domain
reviewer before any real use. Run ``python -m app.seed`` to seed an empty database.
"""

from __future__ import annotations

import io
import random
import uuid
from datetime import timedelta
from pathlib import Path

from docx import Document
from PIL import Image, ImageDraw
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import CONTRACT_VERSION, get_settings
from app.core.security import Principal, hash_password
from app.models import (
    AnalyticsEvent,
    ContextCode,
    ContextKind,
    DistributionClass,
    LanguageVariant,
    ObjectVersion,
    Organisation,
    OrgKind,
    RiskClass,
    Scenario,
    ScenarioAttempt,
    User,
    utcnow,
)
from app.schemas.contracts import C1ContextRequest, C5AnalyticsEvent
from app.services import analytics, delivery, governance, media, practice
from app.services.common import pseudonym
from app.services.extraction import HeuristicExtractor

TENANT = "logistics"  # the client organisation the core fixture works on
SWIFT = "swift"
DEMO_PASSWORD = "demo1234"
FIXTURES = Path(__file__).parent / "fixtures"

STAFF = {
    "admin",
    "asha.author",
    "vikram.sme",
    "meera.sme",
    "kavya.bilingual",
    "ravi.hazard",
    "nisha.analyst",
}

USERS = [
    ("admin", "Platform Admin", ["admin"], None),
    ("asha.author", "Asha Rao (Content author)", ["author"], None),
    ("vikram.sme", "Vikram Iyer (SME reviewer)", ["sme"], None),
    ("meera.sme", "Meera Nair (SME reviewer)", ["sme"], None),
    ("kavya.bilingual", "Kavya Gowda (Kannada bilingual reviewer)", ["bilingual_reviewer"], None),
    ("ravi.hazard", "Ravi Shetty (Independent hazard checker)", ["hazard_reviewer"], None),
    ("nisha.analyst", "Nisha Menon (Analyst)", ["analyst"], None),
    ("arjun.rider", "Arjun (Delivery associate)", ["worker"], "delivery_associate"),
    ("lakshmi.tech", "Lakshmi (Maintenance technician)", ["worker"], "maintenance_technician"),
    ("deepa.supervisor", "Deepa (Hub supervisor)", ["worker"], "hub_supervisor"),
]

CONTEXT = [
    (ContextKind.ROLE, "delivery_associate", "Delivery associate"),
    (ContextKind.ROLE, "maintenance_technician", "Maintenance technician"),
    (ContextKind.ROLE, "hub_supervisor", "Hub supervisor"),
    (ContextKind.TASK, "T-PICKUP", "Parcel pickup"),
    (ContextKind.TASK, "T-COD-REVIEW", "Cash-on-delivery discrepancy review"),
    (ContextKind.TASK, "T-CONV-INSPECT", "Conveyor daily inspection"),
    (ContextKind.TASK, "T-RETURNS", "Customer return collection (no approved SOP yet)"),
    (ContextKind.SITUATION, "DAMAGED_PACKAGE", "Damaged packaging"),
    (ContextKind.SITUATION, "ADDRESS_MISMATCH", "Address mismatch"),
    (ContextKind.SITUATION, "LEAKING_CONTENTS", "Leaking contents (not yet covered)"),
    (ContextKind.ASSET, "EQ-1000-A", "Conveyor line A (synthetic)"),
    (ContextKind.ASSET, "EQ-1000-B", "Conveyor line B (synthetic)"),
    (ContextKind.ASSET, "EQ-2000-X", "Sorter X (synthetic, unrelated asset)"),
    (ContextKind.EQUIPMENT_MODEL, "CV-1000", "Conveyor model CV-1000 (fictional)"),
]

CONVEYOR_SOP = [
    ("meta", "Document ID: SOP-MT-007"),
    ("meta", "Title: Conveyor CV-1000 daily inspection"),
    ("meta", "Language: en"),
    ("meta", "Roles: maintenance_technician"),
    ("meta", "Task ID: T-CONV-INSPECT"),
    ("meta", "Equipment model: CV-1000"),
    ("meta", "Assets: EQ-1000-A, EQ-1000-B"),
    ("meta", "Escalation route: Shift engineer on radio channel 3"),
    ("h1", "Purpose"),
    ("p", "Synthetic procedure for a fictional conveyor, for demonstration only."),
    ("h1", "Daily inspection of conveyor CV-1000"),
    (
        "p",
        "Before you begin, confirm the conveyor is stopped and the isolator is locked in the "
        "OFF position.",
    ),
    ("p", "Warning: Never reach into the belt area while the isolator is ON."),
    ("num", "Check the emergency stop button EST-1 by pressing and releasing it."),
    ("num", "Inspect the belt for cuts longer than 20 mm."),
    ("num", "Check the belt tension: deflection must be between 10 mm and 15 mm at the midpoint."),
    ("num", "Check that guard G-2 is fitted and all four bolts are tight."),
    ("num", "Record the readings in the inspection log."),
    ("p", "Do not restart the conveyor if any check fails."),
    ("p", "Escalate to the shift engineer if a belt cut is longer than 20 mm."),
]

KANNADA = {
    "sop-dl-014.standard-parcel-pickup": (
        "ಸಾಮಾನ್ಯ ಪಾರ್ಸೆಲ್ ಪಿಕಪ್",
        [
            "ಆ್ಯಪ್‌ನಲ್ಲಿ ತೋರಿಸಿರುವ ಪಿಕಪ್ ಕೋಡ್ ಪಾರ್ಸೆಲ್ ಮೇಲಿನ ಲೇಬಲ್‌ಗೆ ಹೊಂದಿಕೆಯಾಗುತ್ತದೆಯೇ ಎಂದು ಖಚಿತಪಡಿಸಿಕೊಳ್ಳಿ.",
            "ಪಾರ್ಸೆಲ್ ಎತ್ತುವ ಮೊದಲು ಅದರ ಬಾರ್‌ಕೋಡ್ ಸ್ಕ್ಯಾನ್ ಮಾಡಿ.",
            "ಪಾರ್ಸೆಲ್ ತೂಕ 15 kg ಗಿಂತ ಹೆಚ್ಚಿಲ್ಲ ಎಂದು ಪರಿಶೀಲಿಸಿ; 15 kg ಗಿಂತ ಹೆಚ್ಚಿನ ಪಾರ್ಸೆಲ್‌ಗಳನ್ನು ಇಬ್ಬರು ಸೇರಿ ಎತ್ತಬೇಕು.",
            "ಪಾರ್ಸೆಲ್ ಅನ್ನು ಡೆಲಿವರಿ ಬ್ಯಾಗ್‌ನಲ್ಲಿ ನೇರವಾಗಿ ಇಟ್ಟು ಬ್ಯಾಗ್ ಮುಚ್ಚಿ.",
            "ಆ್ಯಪ್‌ನಲ್ಲಿ ಪಿಕಪ್ ಪೂರ್ಣಗೊಂಡಿದೆ ಎಂದು ಗುರುತಿಸಿ.",
        ],
    ),
    "sop-dl-014.damaged-packaging-at-pickup": (
        "ಪಿಕಪ್ ಸಮಯದಲ್ಲಿ ಹಾನಿಗೊಳಗಾದ ಪ್ಯಾಕೇಜಿಂಗ್",
        [
            "ಹೊರಗಿನ ಪ್ಯಾಕೇಜಿಂಗ್ ಹರಿದಿದ್ದರೆ, ಒದ್ದೆಯಾಗಿದ್ದರೆ ಅಥವಾ ಜಜ್ಜಿಹೋಗಿದ್ದರೆ, ಪಾರ್ಸೆಲ್ ಅನ್ನು ಸಾಮಾನ್ಯವಾಗಿ ಸ್ವೀಕರಿಸಬೇಡಿ.",
            "ಆ್ಯಪ್‌ನಲ್ಲಿ ಪಿಕಪ್ ಅನ್ನು ತಾತ್ಕಾಲಿಕವಾಗಿ ನಿಲ್ಲಿಸಿ.",
            "ಹಾನಿಯ ಎರಡು ಫೋಟೋಗಳನ್ನು ತೆಗೆಯಿರಿ: ಒಂದು ಲೇಬಲ್‌ನದು ಮತ್ತು ಇನ್ನೊಂದು ಹಾನಿಯಾದ ಭಾಗದ್ದು.",
            'ಎಕ್ಸೆಪ್ಶನ್ ಫಾರ್ಮ್‌ನಲ್ಲಿ ಸ್ಥಿತಿಯನ್ನು "Damaged at pickup" ಎಂದು ದಾಖಲಿಸಿ.',
            "ಸೋರುತ್ತಿರುವ ವಸ್ತುಗಳನ್ನು ಮುಟ್ಟಬೇಡಿ; ಕನಿಷ್ಠ 1 m ದೂರದಲ್ಲಿರಿ ಮತ್ತು ಸೂಚನೆಗಳಿಗಾಗಿ ಕಾಯಿರಿ.",
            "ಪ್ಯಾಕೇಜಿಂಗ್ ಅನ್ನು ನೀವೇ ಸರಿಪಡಿಸಬೇಡಿ ಅಥವಾ ಮತ್ತೆ ಟೇಪ್ ಮಾಡಬೇಡಿ.",
            "ಕಳುಹಿಸುವವರು ಪಾರ್ಸೆಲ್ ಹಸ್ತಾಂತರಿಸಲು ಒತ್ತಾಯಿಸಿದರೆ ಹಬ್ ಮೇಲ್ವಿಚಾರಕರಿಗೆ ತಿಳಿಸಿ.",
        ],
    ),
}

SCENARIO = {
    "situation": "At pickup, the parcel's outer packaging is visibly torn. (Fictional scenario; "
    "not a client-approved SOP.)",
    "rules": [
        {"id": "R1", "description": "Do not accept a damaged parcel as normal"},
        {"id": "R2", "description": "Record the condition before continuing"},
        {"id": "R3", "description": "Do not repair the packaging yourself"},
    ],
    "guided": {
        "prompt": "You arrive for a pickup and the outer packaging is visibly torn. What do you do?",
        "hints": [
            "Open the 'Damaged packaging at pickup' procedure.",
            "Think about who is responsible if the damage is only found at handover.",
        ],
        "choices": [
            {
                "id": "A",
                "label": "Accept it and continue the trip",
                "consequence": "The damage is only discovered at handover; responsibility is unclear.",
                "feedback": "A damaged parcel must not be accepted as normal, and its condition must "
                "be recorded at pickup.",
                "rule_results": {"R1": False, "R2": False, "R3": True},
            },
            {
                "id": "B",
                "label": "Pause, record the condition and open the approved exception procedure",
                "consequence": "The condition is documented at pickup and the hub can decide what "
                "happens next.",
                "feedback": "Correct: this follows the approved exception procedure.",
                "rule_results": {"R1": True, "R2": True, "R3": True},
            },
            {
                "id": "C",
                "label": "Improvise a fix with tape and continue",
                "consequence": "The original damage is hidden; the evidence is lost.",
                "feedback": "Never repair or re-tape the packaging yourself; record it instead.",
                "rule_results": {"R1": False, "R2": False, "R3": False},
            },
        ],
    },
    "independent": {
        "prompt": "At a pickup the box is crushed on one corner and the sender is in a hurry. "
        "What do you do?",
        "hints": [],
        "choices": [
            {
                "id": "W",
                "label": "Refuse and leave without recording anything",
                "consequence": "Nobody knows why the pickup failed.",
                "feedback": "Refusing is not enough: the condition must be recorded.",
                "rule_results": {"R1": True, "R2": False, "R3": True},
            },
            {
                "id": "X",
                "label": "Tape the corner so it looks neat, then scan it",
                "consequence": "The damage is concealed and responsibility shifts to you.",
                "feedback": "Do not repair the packaging, and do not accept it as normal.",
                "rule_results": {"R1": False, "R2": False, "R3": False},
            },
            {
                "id": "Y",
                "label": "Accept it because the sender is waiting",
                "consequence": "The damage is only discovered at handover.",
                "feedback": "Time pressure does not change the procedure.",
                "rule_results": {"R1": False, "R2": False, "R3": True},
            },
            {
                "id": "Z",
                "label": "Pause the pickup, photograph the damage and record it in the "
                "exception form",
                "consequence": "The exception is documented and escalated correctly.",
                "feedback": "Correct: this meets every rule.",
                "rule_results": {"R1": True, "R2": True, "R3": True},
            },
        ],
    },
}


# ------------------------------------------------------------------------- fixtures


def conveyor_docx() -> bytes:
    doc = Document()
    for kind, text in CONVEYOR_SOP:
        if kind == "h1":
            doc.add_heading(text, level=1)
        elif kind == "num":
            doc.add_paragraph(text, style="List Number")
        else:
            doc.add_paragraph(text)
    buffer = io.BytesIO()
    doc.save(buffer)
    return buffer.getvalue()


def conveyor_diagram_png() -> bytes:
    """A deliberately generic, synthetic line drawing of a conveyor (no real geometry)."""
    img = Image.new("RGB", (900, 420), "white")
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((80, 170, 820, 250), radius=40, outline="#222", width=5)
    for x in (120, 780):
        d.ellipse((x - 34, 176, x + 34, 244), outline="#222", width=4)
    for x in range(200, 720, 80):
        d.line((x, 176, x, 244), fill="#999", width=2)
    d.rectangle((560, 90, 760, 160), outline="#555", width=4)  # guard
    d.ellipse((140, 60, 200, 120), outline="#a11", width=6)  # e-stop
    d.line((170, 120, 170, 170), fill="#555", width=3)
    d.rectangle((60, 260, 100, 380), outline="#555", width=3)  # leg
    d.rectangle((800, 260, 840, 380), outline="#555", width=3)
    d.text((20, 395), "SYNTHETIC DIAGRAM - fictional conveyor, not real equipment", fill="#666")
    buffer = io.BytesIO()
    img.save(buffer, format="PNG")
    return buffer.getvalue()


# ------------------------------------------------------------------------- helpers


def _principal(user: User) -> Principal:
    return Principal(
        user_id=user.id,
        tenant_id=TENANT,
        home_org=user.tenant_id,
        display_name=user.display_name,
        roles=tuple(user.roles),
        work_role=user.work_role,
    )


def _resolve_all_uncertain(db: Session, sme: Principal, version: ObjectVersion) -> None:
    variant = version.source_variant
    assert variant is not None
    blocks = [{**b, "uncertain": False, "uncertainty_note": ""} for b in variant.blocks]
    governance.update_draft(db, sme, version, blocks=blocks)


def _translate(
    db: Session,
    translator: Principal,
    reviewer: Principal,
    hazard: Principal,
    version: ObjectVersion,
) -> LanguageVariant:
    title, texts = KANNADA[version.knowledge_object.object_key]
    source = version.source_variant
    assert source is not None and len(texts) == len(source.blocks)
    blocks = [{"id": b["id"], "text": t} for b, t in zip(source.blocks, texts, strict=True)]
    variant = governance.upsert_translation(
        db, translator, version, language="kn", title=title, blocks=blocks
    )
    governance.bilingual_approve(
        db,
        reviewer,
        variant,
        "Demonstration translation; native-speaker review still required before real use.",
    )
    if variant.state.value != "approved":
        governance.hazard_check(
            db,
            hazard,
            variant,
            "Hazard, prohibition and escalation text checked against English source.",
        )
    return variant


def _publish(
    db: Session,
    sme: Principal,
    version: ObjectVersion,
    risk: RiskClass | None,
    dist: DistributionClass,
) -> ObjectVersion:
    governance.submit_for_review(db, sme, version)
    return governance.approve_and_publish(
        db,
        sme,
        version,
        risk_class=risk,
        distribution_class=dist,
        effective_from=utcnow() - timedelta(days=30),
    )


# ------------------------------------------------------------------------- seed


def seed_if_empty(db: Session) -> bool:
    if db.scalar(select(func.count()).select_from(User)):
        return False
    seed(db)
    return True


def seed(db: Session, *, with_activity: bool = True) -> None:
    users = {}
    db.add(Organisation(key=SWIFT, name="Swift Solutions", short_name="Swift", kind=OrgKind.SWIFT))
    db.add(
        Organisation(
            key=TENANT,
            name="Synthetic Logistics Co.",
            short_name="Synthetic Logistics",
            languages=["en", "kn"],
        )
    )
    for username, name, roles, work_role in USERS:
        user = User(
            tenant_id=SWIFT if username in STAFF else TENANT,
            username=username,
            display_name=name,
            password_hash=hash_password(DEMO_PASSWORD),
            roles=roles,
            work_role=work_role,
        )
        db.add(user)
        users[username] = user
    for kind, code, label in CONTEXT:
        db.add(ContextCode(tenant_id=TENANT, kind=kind, code=code, label=label))
    db.flush()
    p = {k: _principal(u) for k, u in users.items()}
    author, sme, sme2 = p["asha.author"], p["vikram.sme"], p["meera.sme"]

    # Source 1: Markdown SOP with four procedures.
    sop1 = governance.upload_source(
        db,
        author,
        filename="sop-dl-014-parcel-pickup.md",
        data=(FIXTURES / "sop-dl-014-parcel-pickup.md").read_bytes(),
        rights_cleared=True,
        rights_note="Synthetic content written for the demonstrator",
        synthetic=True,
    )
    report = governance.extract_drafts(db, author, sop1, HeuristicExtractor())
    drafts = {v.knowledge_object.object_key: v for v in report.created_versions}

    pickup = drafts["sop-dl-014.standard-parcel-pickup"]
    _publish(db, sme, pickup, RiskClass.LOW, DistributionClass.GENERAL)
    _translate(db, author, p["kavya.bilingual"], p["ravi.hazard"], pickup)

    damaged = drafts["sop-dl-014.damaged-packaging-at-pickup"]
    _resolve_all_uncertain(db, sme2, damaged)
    _publish(db, sme, damaged, RiskClass.MEDIUM, DistributionClass.GENERAL)
    _translate(db, author, p["kavya.bilingual"], p["ravi.hazard"], damaged)

    cod = drafts["sop-dl-014.cash-on-delivery-discrepancy-review"]
    _publish(db, sme, cod, RiskClass.MEDIUM, DistributionClass.RESTRICTED)

    # Left in review on purpose: it has a flagged block the SME must resolve.
    governance.submit_for_review(db, author, drafts["sop-dl-014.address-mismatch-at-pickup"])

    # Source 2: DOCX SOP for a fictional conveyor, HIGH risk, English only for now.
    sop2 = governance.upload_source(
        db,
        author,
        filename="sop-mt-007-conveyor-inspection.docx",
        data=conveyor_docx(),
        rights_cleared=True,
        rights_note="Synthetic content written for the demonstrator",
        synthetic=True,
    )
    conveyor = governance.extract_drafts(db, author, sop2, HeuristicExtractor()).created_versions[0]
    _publish(db, sme, conveyor, RiskClass.HIGH, DistributionClass.GENERAL)

    # Controlled media: slides, the unaltered source diagram and an annotated overlay.
    for version, lang in ((pickup, "en"), (pickup, "kn"), (damaged, "en"), (conveyor, "en")):
        variant = version.variant(lang)
        assert variant is not None
        # Localized media is signed off by the bilingual reviewer; source-language by an SME.
        approver = p["kavya.bilingual"] if lang != "en" else sme
        media.approve_media(db, approver, media.create_slide(db, author, version, variant))
    figure = media.import_source_figure(
        db,
        author,
        conveyor,
        filename="conveyor-cv1000-synthetic.png",
        data=conveyor_diagram_png(),
        rights_id="SYN-IMG-001",
        license_note="Synthetic drawing created for the demonstrator",
    )
    media.approve_media(db, sme, figure)
    en_variant = conveyor.variant("en")
    assert en_variant is not None
    annotated = media.annotate_figure(
        db,
        author,
        conveyor,
        en_variant,
        figure,
        [
            {"x": 18.9, "y": 21.0, "label": "Emergency stop EST-1"},
            {"x": 73.0, "y": 30.0, "label": "Guard G-2"},
            {"x": 50.0, "y": 50.0, "label": "Belt (inspect for cuts longer than 20 mm)"},
        ],
    )
    media.approve_media(db, sme, annotated)

    practice.create_scenario(
        db,
        author,
        scenario_key="damaged-package-pickup",
        title="Damaged packaging at pickup",
        task_id="T-PICKUP",
        linked_object_key="sop-dl-014.damaged-packaging-at-pickup",
        definition=SCENARIO,
    )
    db.flush()
    if with_activity:
        generate_activity(db, p)


def generate_activity(db: Session, p: dict[str, Principal], seed_value: int = 42) -> None:
    """Synthetic usage produced by calling the real delivery, practice and event APIs."""
    rng = random.Random(seed_value)
    rider, tech, sup = p["arjun.rider"], p["lakshmi.tech"], p["deepa.supervisor"]
    patterns: list[tuple[Principal, dict, int]] = [
        (rider, {"task_id": "T-PICKUP", "language": "en"}, 40),
        (rider, {"task_id": "T-PICKUP", "language": "kn"}, 22),
        (rider, {"task_id": "T-PICKUP", "situation_code": "DAMAGED_PACKAGE", "language": "en"}, 26),
        (rider, {"task_id": "T-PICKUP", "situation_code": "DAMAGED_PACKAGE", "language": "kn"}, 14),
        (rider, {"task_id": "T-PICKUP", "situation_code": "ADDRESS_MISMATCH", "language": "en"}, 9),
        (rider, {"task_id": "T-PICKUP", "situation_code": "LEAKING_CONTENTS", "language": "en"}, 6),
        (rider, {"task_id": "T-RETURNS", "language": "en"}, 7),
        (rider, {"task_id": "T-COD-REVIEW", "language": "en"}, 5),
        (rider, {"query": "parcel packaging is torn", "language": "en"}, 8),
        (rider, {"query": "parcel weight limit kg", "language": "en"}, 6),
        (tech, {"task_id": "T-CONV-INSPECT", "equipment_model": "CV-1000", "language": "en"}, 24),
        (tech, {"task_id": "T-CONV-INSPECT", "asset_id": "EQ-1000-A", "language": "en"}, 12),
        (tech, {"task_id": "T-CONV-INSPECT", "language": "en"}, 7),
        (tech, {"task_id": "T-CONV-INSPECT", "asset_id": "EQ-1000-A", "language": "kn"}, 6),
        (tech, {"task_id": "T-CONV-INSPECT", "asset_id": "EQ-2000-X", "language": "en"}, 5),
        (sup, {"task_id": "T-COD-REVIEW", "language": "en"}, 10),
    ]
    for principal, ctx, count in patterns:
        for _ in range(count):
            req = C1ContextRequest(
                contract_version=CONTRACT_VERSION,
                tenant_id=TENANT,
                request_id=uuid.uuid4().hex,
                host_app_id="demo-mobile",
                host_version="0.1.0",
                **ctx,
            )
            response = delivery.resolve(db, principal, req)
            if response.outcome.value == "answer" and response.media_refs and rng.random() < 0.6:
                ref = rng.choice(response.media_refs)
                names = ["media.opened"]
                if ref.type == "narration" and rng.random() < 0.7:
                    names.append("media.played")
                for name in names:
                    analytics.ingest_event(
                        db,
                        principal,
                        C5AnalyticsEvent(
                            event_name=name,
                            schema_version=CONTRACT_VERSION,
                            event_id=uuid.uuid4().hex,
                            tenant=TENANT,
                            actor=pseudonym(principal.user_id),
                            timestamp=utcnow(),
                            context={"task_id": req.task_id, "media_type": ref.type},
                            object_id=response.object_id,
                            object_version=response.object_version,
                            language=req.language,
                            outcome="ok",
                            channel="demo-mobile",
                        ),
                    )

    scenario = db.scalar(select(Scenario).where(Scenario.tenant_id == TENANT))
    assert scenario is not None
    for _ in range(34):
        choice = rng.choices(["A", "B", "C"], weights=[3, 6, 1])[0]
        practice.attempt(db, rider, scenario, "guided", choice, hints_used=rng.randint(0, 2))
    for _ in range(21):
        choice = rng.choices(["W", "X", "Y", "Z"], weights=[2, 1, 2, 6])[0]
        practice.attempt(db, rider, scenario, "independent", choice)
    db.flush()

    now = utcnow()
    for event in db.scalars(select(AnalyticsEvent).where(AnalyticsEvent.tenant_id == TENANT)):
        event.occurred_at = now - timedelta(days=rng.randint(0, 27), minutes=rng.randint(0, 900))
    for row in db.scalars(select(ScenarioAttempt).where(ScenarioAttempt.tenant_id == TENANT)):
        row.created_at = now - timedelta(days=rng.randint(0, 27), minutes=rng.randint(0, 900))


def main() -> None:
    from app.core.db import session_scope
    from app.main import init_db

    if get_settings().environment != "production":
        init_db()
    with session_scope() as db:
        print("seeded" if seed_if_empty(db) else "database already has users; nothing to do")


if __name__ == "__main__":
    main()
