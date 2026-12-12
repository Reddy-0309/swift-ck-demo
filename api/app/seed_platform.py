"""Synthetic platform data: Swift, five fictional client organisations and 90 days of use.

Everything is created through the real governed workflow (upload, extract, review, publish,
translate, media, practice, package) with the clock shifted so the audit trail, review
effort and package history look like real work. Every organisation, person, code and
procedure is fictional. Indic wording is a demonstration draft that still needs review by a
qualified native-speaker domain reviewer before any real use.

Run ``python -m app.seed_platform`` to seed an empty database.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import random
import shutil
import subprocess
import tempfile
import uuid
from datetime import timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import CONTRACT_VERSION, get_settings
from app.core.security import Principal, hash_password
from app.models import (
    AnalyticsEvent,
    ContextCode,
    ContextKind,
    DistributionClass,
    Host,
    ObjectVersion,
    Organisation,
    OrgKind,
    RiskClass,
    Scenario,
    User,
    set_clock_offset,
    utcnow,
)
from app.schemas.contracts import C1ContextRequest
from app.seed import conveyor_diagram_png, conveyor_docx
from app.services import delivery, governance, hosts, media, packaging, practice, programmes
from app.services.common import pseudonym
from app.services.extraction import HeuristicExtractor

FIXTURES = Path(__file__).parent / "fixtures"
CONTENT: dict[str, Any] = json.loads((FIXTURES / "platform_content.json").read_text("utf-8"))
DEMO_PASSWORD = "demo1234"
SWIFT = "swift"
DAY = timedelta(days=1)
ACTIVITY_DAYS = 90
LANGS = ["en", "kn", "ta", "te", "hi", "ml", "mr", "bn"]

# --------------------------------------------------------------------------- people

STAFF = [
    ("admin", "Platform Admin", ["admin"]),
    ("asha.author", "Asha Rao (Content author)", ["author"]),
    ("vikram.sme", "Vikram Iyer (SME reviewer)", ["sme"]),
    ("meera.sme", "Meera Nair (SME reviewer)", ["sme"]),
    (
        "kavya.bilingual",
        "Kavya Gowda (Bilingual reviewer, Indic languages)",
        ["bilingual_reviewer"],
    ),
    ("ravi.hazard", "Ravi Shetty (Independent hazard checker)", ["hazard_reviewer"]),
    ("nisha.analyst", "Nisha Menon (Analyst)", ["analyst"]),
]

CLIENT_USERS: dict[str, list[tuple[str, str, list[str], str | None]]] = {
    "logistics": [
        ("sunita.ops", "Sunita Rao (Head of Operations Training)", ["client_admin"], None),
        ("manoj.lnd", "Manoj Pillai (Learning and development)", ["learning_lead"], None),
        ("arjun.rider", "Arjun (Delivery associate)", ["worker"], "delivery_associate"),
        ("deepa.supervisor", "Deepa (Hub supervisor)", ["worker"], "hub_supervisor"),
    ],
    "manufacturing": [
        ("rohan.hr", "Rohan Mehta (Plant HR and training)", ["client_admin"], None),
        ("anita.lnd", "Anita Das (Learning and development)", ["learning_lead"], None),
        ("lakshmi.tech", "Lakshmi (Maintenance technician)", ["worker"], "maintenance_technician"),
        ("karthik.forklift", "Karthik (Forklift operator)", ["worker"], "forklift_operator"),
    ],
    "bank": [
        ("neha.clo", "Neha Kulkarni (Chief Learning Officer)", ["client_admin"], None),
        ("suresh.lnd", "Suresh Hegde (Learning and development)", ["learning_lead"], None),
        ("farhan.officer", "Farhan (Branch officer)", ["worker"], "branch_officer"),
        ("bhavana.manager", "Bhavana (Branch manager)", ["worker"], "branch_manager"),
    ],
    "retail": [
        ("imran.ops", "Imran Sheikh (Store operations training)", ["client_admin"], None),
        ("divya.lnd", "Divya Joshi (Learning and development)", ["learning_lead"], None),
        ("priya.store", "Priya (Store associate)", ["worker"], "store_associate"),
    ],
    "egov": [
        ("lata.portal", "Lata Bhat (Portal programme lead)", ["client_admin"], None),
        ("citizen.demo", "Citizen applicant (demonstration)", ["worker"], "applicant"),
        (
            "officer.verify",
            "Verification officer (demonstration)",
            ["worker"],
            "verification_officer",
        ),
    ],
}

EGOV = {
    "key": "egov",
    "name": "Nadu e-Governance Portal",
    "short_name": "Nadu e-Governance",
    "industry": "Government online services",
    "location": "State citizen-services portal",
    "workforce": 66,
    "prefixes": ["sop-gv"],
    "languages": ["en", "hi"],
    "delivery_model": "B",
    "delivery_note": (
        "Live governed answers called from the portal's own backend; the portal never holds "
        "the knowledge itself."
    ),
    "maturity": "dynamic",
    "sponsor": "Director, Citizen Services",
    "colour": "#a1511f",
}

# --------------------------------------------------------------------------- context codes

CONTEXT: dict[str, list[tuple[ContextKind, str, str]]] = {
    "logistics": [
        (ContextKind.ROLE, "delivery_associate", "Delivery associate"),
        (ContextKind.ROLE, "hub_supervisor", "Hub supervisor"),
        (ContextKind.TASK, "T-PICKUP", "Parcel pickup"),
        (ContextKind.TASK, "T-COD-REVIEW", "Cash-on-delivery discrepancy review"),
        (ContextKind.TASK, "T-RETURNS", "Customer return collection (no approved SOP yet)"),
        (ContextKind.SITUATION, "DAMAGED_PACKAGE", "Damaged packaging"),
        (ContextKind.SITUATION, "ADDRESS_MISMATCH", "Address mismatch"),
        (ContextKind.SITUATION, "LEAKING_CONTENTS", "Leaking contents (not yet covered)"),
    ],
    "manufacturing": [
        (ContextKind.ROLE, "maintenance_technician", "Maintenance technician"),
        (ContextKind.ROLE, "forklift_operator", "Forklift operator"),
        (ContextKind.TASK, "T-CONV-INSPECT", "Conveyor daily inspection"),
        (ContextKind.TASK, "T-LOTO", "Lockout and tagout"),
        (ContextKind.TASK, "T-FORKLIFT-CHECK", "Forklift pre-use check"),
        (ContextKind.ASSET, "EQ-1000-A", "Conveyor line A (synthetic)"),
        (ContextKind.ASSET, "EQ-1000-B", "Conveyor line B (synthetic)"),
        (ContextKind.ASSET, "EQ-2000-X", "Sorter X (synthetic, unrelated asset)"),
        (ContextKind.ASSET, "FL-25-01", "Forklift FL-25-01 (synthetic)"),
        (ContextKind.ASSET, "FL-25-02", "Forklift FL-25-02 (synthetic)"),
        (ContextKind.EQUIPMENT_MODEL, "CV-1000", "Conveyor model CV-1000 (fictional)"),
        (ContextKind.EQUIPMENT_MODEL, "FL-25", "Forklift model FL-25 (fictional)"),
    ],
    "bank": [
        (ContextKind.ROLE, "branch_officer", "Branch officer"),
        (ContextKind.ROLE, "branch_manager", "Branch manager"),
        (ContextKind.TASK, "T-CASH-OPEN", "Opening the cash counter"),
        (ContextKind.TASK, "T-KYC-CHECK", "Customer identity check"),
        (ContextKind.TASK, "T-SUSPICIOUS-TXN", "Suspicious transaction"),
    ],
    "retail": [
        (ContextKind.ROLE, "store_associate", "Store associate"),
        (ContextKind.TASK, "T-SPILL", "Spill on the shop floor"),
        (ContextKind.TASK, "T-FIRE-CHECK", "Fire exit and extinguisher check"),
        (ContextKind.TASK, "T-CUSTOMER-INJURY", "Customer injury (in review)"),
    ],
    "egov": [
        (ContextKind.ROLE, "applicant", "Citizen applicant"),
        (ContextKind.ROLE, "verification_officer", "Verification officer"),
        (ContextKind.TASK, "T-FORM-APPLICANT", "Applicant details section"),
        (ContextKind.TASK, "T-FORM-ADDRESS", "Proof of address"),
        (ContextKind.TASK, "T-VERIFY-INCOME", "Income-proof review (officers)"),
    ],
}

# Hosts: (org, host_key, name, kind, delivery_model, note)
HOSTS = [
    (
        "logistics",
        "rider-app",
        "Rider app (Synthetic Logistics)",
        "generic",
        "A",
        "Knowledge package installed in the rider app and linked from each LMS module.",
    ),
    (
        "manufacturing",
        "plant-floor",
        "Plant-floor terminal (Ironleaf)",
        "generic",
        "B",
        "Live governed answers for maintenance and forklift tasks.",
    ),
    (
        "bank",
        "core-banking-help",
        "Core-banking help panel (Tamarind)",
        "bank_help",
        "A",
        "Stage B host: general help from the package, restricted guidance via the bank's backend.",
    ),
    (
        "retail",
        "store-app",
        "Store associate app (Corner Basket)",
        "generic",
        "A",
        "Knowledge package installed in the store associate app.",
    ),
    (
        "egov",
        "residence-form",
        "Residence certificate e-form (Nadu)",
        "gov_form",
        "B",
        "Stage C host: live governed API called by the portal's own backend.",
    ),
]


def host_credentials(host_key: str) -> tuple[str, str] | None:
    """Deterministic demo credentials so the host demo servers can be configured without
    copying keys around. Only when ``SCK_SEED_HOST_SECRET`` is set (never in real use)."""
    secret = os.environ.get("SCK_SEED_HOST_SECRET")
    if not secret:
        return None
    digest = hmac.new(secret.encode(), host_key.encode(), hashlib.sha256).hexdigest()
    key = f"sck_host_{digest[:8]}_{digest[8:56]}"
    signing = hmac.new(secret.encode(), f"signing:{host_key}".encode(), hashlib.sha256).hexdigest()
    return key, signing


# --------------------------------------------------------------------------- workforce

MIX_LOGISTICS = [
    ("hi", 22),
    ("kn", 18),
    ("en", 16),
    ("ta", 12),
    ("te", 12),
    ("mr", 9),
    ("bn", 6),
    ("ml", 5),
]
KINDS: dict[str, dict[str, Any]] = {
    "delivery": {
        "org": "logistics",
        "role": "delivery_associate",
        "count": 84,
        "rate": 0.62,
        "mix": MIX_LOGISTICS,
    },
    "supervisor": {
        "org": "logistics",
        "role": "hub_supervisor",
        "count": 14,
        "rate": 0.4,
        "mix": MIX_LOGISTICS,
    },
    "technician": {
        "org": "manufacturing",
        "role": "maintenance_technician",
        "count": 26,
        "rate": 0.5,
        "mix": [("ta", 40), ("kn", 20), ("ml", 12), ("en", 13), ("hi", 10), ("te", 5)],
    },
    "forklift": {
        "org": "manufacturing",
        "role": "forklift_operator",
        "count": 20,
        "rate": 0.5,
        "mix": [("ta", 48), ("hi", 24), ("en", 22), ("ml", 6)],
    },
    "officer": {
        "org": "bank",
        "role": "branch_officer",
        "count": 30,
        "rate": 0.45,
        "mix": [("kn", 50), ("en", 30), ("hi", 15), ("te", 5)],
    },
    "manager": {
        "org": "bank",
        "role": "branch_manager",
        "count": 8,
        "rate": 0.3,
        "mix": [("kn", 45), ("en", 55)],
    },
    "store": {
        "org": "retail",
        "role": "store_associate",
        "count": 52,
        "rate": 0.4,
        "mix": [("mr", 45), ("hi", 33), ("en", 15), ("bn", 7)],
    },
    "applicant": {
        "org": "egov",
        "role": "applicant",
        "count": 60,
        "rate": 0.3,
        "mix": [("hi", 55), ("en", 45)],
    },
    "verifier": {
        "org": "egov",
        "role": "verification_officer",
        "count": 6,
        "rate": 0.45,
        "mix": [("en", 100)],
    },
}

FREE_TEXT: dict[str, dict[str, list[str]]] = {
    "delivery": {
        "en": ["parcel packaging is torn", "parcel weight limit kg", "box is wet"],
        "hi": ["पैकेजिंग फटी", "पार्सल का वज़न"],
        "kn": ["ಪ್ಯಾಕೇಜಿಂಗ್ ಹಾನಿ", "ಪಾರ್ಸೆಲ್ ತೂಕ"],
        "ta": ["சேதமடைந்த பேக்கேஜிங்"],
        "te": ["దెబ్బతిన్న ప్యాకేజింగ్"],
        "mr": ["खराब पॅकेजिंग"],
        "bn": ["ক্ষতিগ্রস্ত প্যাকেজিং"],
        "ml": ["കേടായ പാക്കേജിംഗ്"],
    },
    "officer": {
        "en": ["photocopy of identity document", "opening cash count differs"],
        "kn": ["ಫೋಟೋಕಾಪಿ ಸ್ವೀಕರಿಸಬೇಡಿ"],
        "hi": ["मूल दस्तावेज़ फ़ोटोकॉपी"],
    },
    "store": {
        "en": ["wet floor sign spill", "extinguisher gauge red"],
        "hi": ["वेट-फ़्लोर साइन"],
        "mr": ["सांडलेले पुसा"],
    },
    "applicant": {
        "en": ["proof of address file size", "date of birth format"],
        "hi": ["जन्म तिथि का प्रारूप"],
    },
}

REQUESTS: dict[str, list[tuple[dict[str, str], int]]] = {
    "technician": [
        ({"task_id": "T-CONV-INSPECT", "equipment_model": "CV-1000"}, 36),
        ({"task_id": "T-CONV-INSPECT", "asset_id": "EQ-1000-A"}, 14),
        ({"task_id": "T-CONV-INSPECT", "asset_id": "EQ-1000-B"}, 10),
        ({"task_id": "T-CONV-INSPECT"}, 6),
        ({"task_id": "T-CONV-INSPECT", "asset_id": "EQ-2000-X"}, 4),
        ({"task_id": "T-LOTO"}, 30),
    ],
    "forklift": [
        ({"task_id": "T-FORKLIFT-CHECK", "asset_id": "FL-25-01"}, 45),
        ({"task_id": "T-FORKLIFT-CHECK", "asset_id": "FL-25-02"}, 35),
        ({"task_id": "T-FORKLIFT-CHECK"}, 12),
        ({"task_id": "T-LOTO"}, 8),
    ],
    "supervisor": [
        ({"task_id": "T-COD-REVIEW"}, 80),
        ({"task_id": "T-PICKUP", "situation_code": "ADDRESS_MISMATCH"}, 20),
    ],
    "delivery": [
        ({"task_id": "T-PICKUP"}, 52),
        ({"task_id": "T-PICKUP", "situation_code": "DAMAGED_PACKAGE"}, 19),
        ({"task_id": "T-PICKUP", "situation_code": "ADDRESS_MISMATCH"}, 7),
        ({"task_id": "T-PICKUP", "situation_code": "LEAKING_CONTENTS"}, 3),
        ({"task_id": "T-RETURNS"}, 5),
        ({"task_id": "T-COD-REVIEW"}, 2),
        ({"query": ""}, 12),
    ],
    "officer": [
        ({"task_id": "T-CASH-OPEN"}, 40),
        ({"task_id": "T-KYC-CHECK"}, 34),
        ({"task_id": "T-SUSPICIOUS-TXN"}, 10),
        ({"query": ""}, 16),
    ],
    "manager": [({"task_id": "T-SUSPICIOUS-TXN"}, 70), ({"task_id": "T-CASH-OPEN"}, 30)],
    "store": [
        ({"task_id": "T-SPILL"}, 38),
        ({"task_id": "T-FIRE-CHECK"}, 34),
        ({"task_id": "T-CUSTOMER-INJURY"}, 16),
        ({"query": ""}, 12),
    ],
    "applicant": [
        ({"task_id": "T-FORM-APPLICANT"}, 50),
        ({"task_id": "T-FORM-ADDRESS"}, 40),
        ({"query": ""}, 10),
    ],
    "verifier": [({"task_id": "T-VERIFY-INCOME"}, 100)],
}

PRACTICE = [
    {
        "key": "damaged-package-pickup",
        "kind": "delivery",
        "per_day": 6,
        "guided": ("B", ["A", "C"]),
        "independent": ("Z", ["W", "Y", "X"]),
    },
    {
        "key": "lockout-restart-request",
        "kind": "technician",
        "per_day": 2,
        "guided": ("B", ["A", "C"]),
        "independent": ("X", ["Z", "Y", "W"]),
    },
    {
        "key": "kyc-name-mismatch",
        "kind": "officer",
        "per_day": 2,
        "guided": ("B", ["A", "C"]),
        "independent": ("X", ["Y", "Z", "W"]),
    },
    {
        "key": "spill-busy-aisle",
        "kind": "store",
        "per_day": 3,
        "guided": ("B", ["A", "C"]),
        "independent": ("X", ["W", "Z", "Y"]),
    },
]

SCENARIO_META = {
    "damaged-package-pickup": (
        "logistics",
        "Damaged packaging at pickup",
        "T-PICKUP",
        "sop-dl-014.damaged-packaging-at-pickup",
    ),
    "lockout-restart-request": (
        "manufacturing",
        "Restart request during lockout",
        "T-LOTO",
        "sop-mt-012.lockout-and-tagout-before-maintenance",
    ),
    "kyc-name-mismatch": (
        "bank",
        "Names that do not match",
        "T-KYC-CHECK",
        "sop-br-003.customer-identity-check-before-account-opening",
    ),
    "spill-busy-aisle": (
        "retail",
        "Spill in a busy aisle",
        "T-SPILL",
        "sop-rt-005.cleaning-up-a-spill-on-the-shop-floor",
    ),
}

ANNOTATION_POSITIONS = [(18.9, 21.0), (73.0, 30.0), (50.0, 50.0)]

# Release plan: (org, source filename, source text key,
#                [(object key, risk, distribution, review minutes, approver)])
R = RiskClass
D = DistributionClass


def _egov_source() -> bytes:
    return (FIXTURES / "sop-gv-001-residence-form.md").read_bytes()


# --------------------------------------------------------------------------- seeding context


class Seeder:
    def __init__(self, db: Session) -> None:
        self.db = db
        self.elapsed = -100 * DAY
        self.users: dict[str, User] = {}
        self.p: dict[str, Principal] = {}
        self.drafts: dict[tuple[str, str], ObjectVersion] = {}
        self.versions: dict[tuple[str, str], ObjectVersion] = {}
        self.rights = {
            "rights_cleared": True,
            "rights_note": "Synthetic content written for the demonstrator",
            "synthetic": True,
        }

    # ---- time
    def tick(self, minutes: float = 0) -> None:
        self.elapsed += timedelta(minutes=minutes)
        set_clock_offset(self.elapsed)

    # ---- people
    def principal(self, username: str, org: str) -> Principal:
        user = self.users[username]
        return Principal(
            user_id=user.id,
            tenant_id=org,
            home_org=user.tenant_id,
            display_name=user.display_name,
            roles=tuple(user.roles),
            work_role=user.work_role,
        )

    def staff(self, org: str) -> dict[str, Principal]:
        return {
            k: self.principal(k, org)
            for k in (
                "asha.author",
                "vikram.sme",
                "meera.sme",
                "kavya.bilingual",
                "ravi.hazard",
                "admin",
            )
        }

    # ---- workflow helpers
    def upload_and_extract(self, org: str, filename: str, data: bytes) -> None:
        s = self.staff(org)
        self.tick(4)
        src = governance.upload_source(
            self.db, s["asha.author"], filename=filename, data=data, **self.rights
        )
        self.tick(3)
        report = governance.extract_drafts(self.db, s["asha.author"], src, HeuristicExtractor())
        for v in report.created_versions:
            self.drafts[(org, v.knowledge_object.object_key)] = v

    def resolve_flags(self, org: str, key: str) -> None:
        version = self.drafts[(org, key)]
        variant = version.source_variant
        if variant and any(b.get("uncertain") for b in variant.blocks):
            blocks = [{**b, "uncertain": False, "uncertainty_note": ""} for b in variant.blocks]
            self.tick(9)
            governance.update_draft(self.db, self.staff(org)["meera.sme"], version, blocks=blocks)

    def publish(
        self,
        org: str,
        key: str,
        risk: RiskClass,
        dist: DistributionClass,
        minutes: float,
        approver: str = "vikram.sme",
    ) -> ObjectVersion:
        s = self.staff(org)
        version = self.drafts[(org, key)]
        self.tick(12)
        governance.submit_for_review(self.db, s["asha.author"], version)
        self.tick(minutes)
        governance.approve_and_publish(
            self.db,
            s[approver],
            version,
            risk_class=risk,
            distribution_class=dist,
            effective_from=utcnow(),
            note="Synthetic demonstration content",
        )
        self.versions[(org, key)] = version
        return version

    def translate(
        self, org: str, key: str, language: str, title: str, texts: list[str], approve: bool = True
    ) -> None:
        s = self.staff(org)
        version = self.versions.get((org, key)) or self.drafts[(org, key)]
        source = version.source_variant
        assert source is not None
        ordered = sorted(source.blocks, key=lambda b: b["order"])
        if len(ordered) != len(texts):
            raise RuntimeError(
                f"Seed: {key}/{language} has {len(texts)} blocks, expected {len(ordered)}"
            )
        self.tick(15)
        variant = governance.upsert_translation(
            self.db,
            s["asha.author"],
            version,
            language=language,
            title=title,
            blocks=[{"id": b["id"], "text": t} for b, t in zip(ordered, texts, strict=True)],
        )
        if not approve:
            return
        self.tick(11 + ord(language[0]) % 9)
        governance.bilingual_approve(
            self.db,
            s["kavya.bilingual"],
            variant,
            "Demonstration translation; native-speaker review still required before real use.",
        )
        if variant.state.value != "approved":
            self.tick(6)
            governance.hazard_check(
                self.db,
                s["ravi.hazard"],
                variant,
                "Warning, prohibition and escalation text checked against the English source.",
            )

    def slides(self, org: str, keys: list[str], skip: set[str] = frozenset()) -> None:
        s = self.staff(org)
        for key in keys:
            if key in skip:
                continue
            version = self.versions[(org, key)]
            for variant in sorted(version.variants, key=lambda v: v.language):
                if variant.state.value != "approved":
                    continue
                self.tick(3)
                slide = media.create_slide(self.db, s["asha.author"], version, variant)
                approver = s["vikram.sme"] if variant.language == "en" else s["kavya.bilingual"]
                media.approve_media(self.db, approver, slide)

    def narration(self, org: str, key: str) -> None:
        """English narration from the exact approved script, using the open-licence flite voice
        as a stand-in for a human recording (rights id and licence note say so)."""
        s = self.staff(org)
        version = self.versions[(org, key)]
        variant = version.variant("en")
        assert variant is not None
        # Narration is generated once with ffmpeg and cached next to the other fixtures, so
        # hosts without ffmpeg (serverless) seed the same audio.
        cache = FIXTURES / "narration" / f"{org}__{key}.mp3"
        if cache.exists():
            data = cache.read_bytes()
        else:
            if not shutil.which("ffmpeg"):
                return
            script = media.narration_script(variant).replace("\n", ". ")
            with tempfile.TemporaryDirectory() as tmp:
                out = Path(tmp) / "n.mp3"
                result = subprocess.run(
                    [
                        "ffmpeg",
                        "-hide_banner",
                        "-loglevel",
                        "error",
                        "-y",
                        "-f",
                        "lavfi",
                        "-i",
                        f"flite=text='{script.replace(chr(39), '')}':voice=slt",
                        "-ac",
                        "1",
                        "-ar",
                        "22050",
                        "-b:a",
                        "32k",
                        str(out),
                    ],
                    capture_output=True,
                    timeout=120,
                    check=False,
                )
                if result.returncode != 0 or not out.exists():
                    return
                data = out.read_bytes()
            try:
                cache.parent.mkdir(parents=True, exist_ok=True)
                cache.write_bytes(data)
            except OSError:
                pass
        self.tick(5)
        item = media.attach_narration(
            self.db,
            s["asha.author"],
            version,
            variant,
            filename="narration-en.mp3",
            data=data,
            rights_id="SYN-VOICE-FLITE",
            license_note="Synthetic voice (flite, open licence) standing in for a human recording",
        )
        media.approve_media(self.db, s["vikram.sme"], item)

    def scenario(self, key: str) -> None:
        org, title, task, linked = SCENARIO_META[key]
        self.tick(20)
        practice.create_scenario(
            self.db,
            self.staff(org)["asha.author"],
            scenario_key=key,
            title=title,
            task_id=task,
            linked_object_key=linked,
            definition=CONTENT["scenarios"][key],
        )

    def package(self, org: str) -> None:
        self.tick(30)
        packaging.export_package(self.db, self.staff(org)["vikram.sme"])


# --------------------------------------------------------------------------- build


def _orgs() -> list[dict[str, Any]]:
    return [*CONTENT["clients"], EGOV]


def seed_if_empty(db: Session) -> bool:
    """Seed a new database, and add the learning demo to one that predates it."""
    from app.seed_lms import seed_lms_if_empty

    if db.scalar(select(func.count()).select_from(User)):
        seed_lms_if_empty(db)
        return False
    seed(db)
    seed_lms_if_empty(db)
    return True


def seed(db: Session, *, with_activity: bool = True) -> None:
    sd = Seeder(db)
    sd.tick(0)
    try:
        _build(sd)
    finally:
        set_clock_offset(timedelta(0))
    if with_activity:
        generate_activity(db, sd)
    db.flush()


def _build(sd: Seeder) -> None:
    db = sd.db
    db.add(
        Organisation(
            key=SWIFT,
            name="Swift Solutions",
            short_name="Swift",
            kind=OrgKind.SWIFT,
            industry="E-learning content for corporate and public organisations",
            colour="#0f5e5a",
            languages=LANGS,
        )
    )
    for o in _orgs():
        db.add(
            Organisation(
                key=o["key"],
                name=o["name"],
                short_name=o["short_name"],
                industry=o["industry"],
                location=o["location"],
                sponsor=o["sponsor"],
                workforce=o["workforce"],
                delivery_model=o["delivery_model"],
                maturity=o["maturity"],
                delivery_note=o["delivery_note"],
                colour=o["colour"],
                languages=o["languages"],
                document_prefixes=o["prefixes"],
            )
        )
    db.flush()
    for username, name, roles in STAFF:
        sd.users[username] = User(
            tenant_id=SWIFT,
            username=username,
            display_name=name,
            password_hash=hash_password(DEMO_PASSWORD),
            roles=roles,
        )
    for org, people in CLIENT_USERS.items():
        for username, name, roles, work_role in people:
            sd.users[username] = User(
                tenant_id=org,
                username=username,
                display_name=name,
                password_hash=hash_password(DEMO_PASSWORD),
                roles=roles,
                work_role=work_role,
            )
    db.add_all(sd.users.values())
    for org, codes in CONTEXT.items():
        for kind, code, label in codes:
            db.add(ContextCode(tenant_id=org, kind=kind, code=code, label=label))
    db.flush()

    src = CONTENT["sources"]
    tr, ctr = CONTENT["translations"], CONTENT["client_translations"]

    # ---------------------------------------------------------------- Synthetic Logistics
    sd.upload_and_extract("logistics", "sop-dl-014-parcel-pickup.md", src["PICKUP_SOP"].encode())
    PICKUP, DAMAGED = "sop-dl-014.standard-parcel-pickup", "sop-dl-014.damaged-packaging-at-pickup"
    ADDRESS, COD = (
        "sop-dl-014.address-mismatch-at-pickup",
        "sop-dl-014.cash-on-delivery-discrepancy-review",
    )
    sd.publish("logistics", PICKUP, R.LOW, D.GENERAL, 18)
    sd.resolve_flags("logistics", DAMAGED)
    sd.publish("logistics", DAMAGED, R.MEDIUM, D.GENERAL, 27)
    sd.publish("logistics", COD, R.MEDIUM, D.RESTRICTED, 22)
    sd.tick(14)  # left in review on purpose: its flagged wording needs an SME decision
    governance.submit_for_review(
        db, sd.staff("logistics")["asha.author"], sd.drafts[("logistics", ADDRESS)]
    )
    sd.package("logistics")  # v1: English only
    for key in (PICKUP, DAMAGED):
        for lang, t in tr[key].items():
            sd.translate("logistics", key, lang, t["title"], t["blocks"])
    sd.slides("logistics", [PICKUP, DAMAGED])
    sd.narration("logistics", PICKUP)
    sd.narration("logistics", DAMAGED)
    sd.scenario("damaged-package-pickup")

    # ---------------------------------------------------------------- Ironleaf Components
    sd.tick(60 * 26)
    sd.upload_and_extract("manufacturing", "sop-mt-007-conveyor-inspection.docx", conveyor_docx())
    sd.upload_and_extract(
        "manufacturing", "sop-mt-012-isolation-and-vehicle-checks.md", src["PLANT_SOP"].encode()
    )
    CONV = "sop-mt-007.daily-inspection-of-conveyor-cv-1000"
    LOTO, FORK = (
        "sop-mt-012.lockout-and-tagout-before-maintenance",
        "sop-mt-012.forklift-pre-use-check",
    )
    sd.publish("manufacturing", CONV, R.HIGH, D.GENERAL, 34)
    sd.publish("manufacturing", LOTO, R.HIGH, D.GENERAL, 41)
    sd.publish("manufacturing", FORK, R.MEDIUM, D.GENERAL, 23, "meera.sme")
    for key in (CONV, LOTO, FORK):
        for lang, t in {**tr.get(key, {}), **ctr.get(key, {})}.items():
            sd.translate("manufacturing", key, lang, t["title"], t["blocks"])
    sd.slides("manufacturing", [CONV, LOTO, FORK])
    figure = media.import_source_figure(
        db,
        sd.staff("manufacturing")["asha.author"],
        sd.versions[("manufacturing", CONV)],
        filename="conveyor-cv1000-synthetic.png",
        data=conveyor_diagram_png(),
        rights_id="SYN-IMG-001",
        license_note="Synthetic drawing created for the demonstrator",
    )
    media.approve_media(db, sd.staff("manufacturing")["vikram.sme"], figure)
    conveyor = sd.versions[("manufacturing", CONV)]
    for lang in sorted(conveyor.variants, key=lambda v: v.language):
        if lang.state.value != "approved":
            continue
        labels = CONTENT["annotation_labels"][lang.language]
        sd.tick(4)
        diagram = media.annotate_figure(
            db,
            sd.staff("manufacturing")["asha.author"],
            conveyor,
            lang,
            figure,
            [{"x": x, "y": y, "label": labels[i]} for i, (x, y) in enumerate(ANNOTATION_POSITIONS)],
        )
        approver = "vikram.sme" if lang.language == "en" else "kavya.bilingual"
        media.approve_media(db, sd.staff("manufacturing")[approver], diagram)
    sd.narration("manufacturing", CONV)
    sd.scenario("lockout-restart-request")

    # ---------------------------------------------------------------- Tamarind Co-operative Bank
    sd.tick(60 * 26)
    sd.upload_and_extract(
        "bank", "sop-br-003-branch-counter-procedures.md", src["BANK_SOP"].encode()
    )
    CASH, KYC = (
        "sop-br-003.opening-the-cash-counter",
        "sop-br-003.customer-identity-check-before-account-opening",
    )
    SUSP = "sop-br-003.suspicious-cash-deposit"
    sd.publish("bank", CASH, R.LOW, D.GENERAL, 16, "meera.sme")
    sd.publish("bank", KYC, R.MEDIUM, D.GENERAL, 29)
    sd.publish("bank", SUSP, R.HIGH, D.RESTRICTED, 37)
    sd.package("bank")  # v1: English only
    for key in (CASH, KYC, SUSP):
        for lang, t in ctr.get(key, {}).items():
            sd.translate("bank", key, lang, t["title"], t["blocks"])
    sd.slides("bank", [CASH, KYC, SUSP], skip={SUSP})
    sd.narration("bank", CASH)
    sd.scenario("kyc-name-mismatch")

    # ---------------------------------------------------------------- Corner Basket Stores
    sd.tick(60 * 26)
    sd.upload_and_extract("retail", "sop-rt-005-store-floor-safety.md", src["STORE_SOP"].encode())
    SPILL, FIRE = (
        "sop-rt-005.cleaning-up-a-spill-on-the-shop-floor",
        "sop-rt-005.daily-fire-exit-and-extinguisher-check",
    )
    INJURY = "sop-rt-005.customer-injury-in-the-store"
    sd.publish("retail", SPILL, R.LOW, D.GENERAL, 14, "meera.sme")
    sd.publish("retail", FIRE, R.MEDIUM, D.GENERAL, 21, "meera.sme")
    sd.tick(18)  # left in review on purpose: "may" is flagged for the expert to settle
    governance.submit_for_review(
        db, sd.staff("retail")["asha.author"], sd.drafts[("retail", INJURY)]
    )
    sd.package("retail")  # v1: English only
    for key in (SPILL, FIRE):
        for lang, t in ctr.get(key, {}).items():
            sd.translate("retail", key, lang, t["title"], t["blocks"])
    for pending in CONTENT["pending"]:
        t = pending["translation"]
        sd.translate(
            "retail", pending["key"], pending["language"], t["title"], t["blocks"], approve=False
        )
    sd.slides("retail", [SPILL, FIRE])
    sd.narration("retail", SPILL)
    sd.scenario("spill-busy-aisle")

    # ---------------------------------------------------------------- Nadu e-Governance Portal
    sd.tick(60 * 26)
    sd.upload_and_extract("egov", "sop-gv-001-residence-form.md", _egov_source())
    GA, GB = (
        "sop-gv-001.filling-the-applicant-details-section",
        "sop-gv-001.attaching-proof-of-address",
    )
    GV = "sop-gv-001.reviewing-income-proof-differences"
    sd.publish("egov", GA, R.LOW, D.GENERAL, 12, "meera.sme")
    sd.publish("egov", GB, R.LOW, D.GENERAL, 14)
    sd.publish("egov", GV, R.MEDIUM, D.RESTRICTED, 25)
    for key, (title, texts) in EGOV_HINDI.items():
        sd.translate("egov", key, "hi", title, texts)
    sd.slides("egov", [GA, GB])

    # ---------------------------------------------------------------- programmes and hosts
    sd.tick(60 * 4)
    for c in CONTENT["clients"]:
        _programme(sd, c["key"], c["programme"])
    _programme(sd, "egov", EGOV_PROGRAMME)
    sd.tick(60 * 4)
    for org in ("logistics", "bank", "retail"):  # v2: all languages, slides and narration
        sd.package(org)
    for org, key, name, kind, model, note in HOSTS:
        creds = host_credentials(key)
        host, _key = hosts.create_host(
            db,
            sd.staff(org)["admin"],
            host_key=key,
            name=name,
            kind=kind,
            delivery_model=model,
            note=note,
            credentials=creds,
        )
    # Deployments reported by the host teams: one current, one behind the latest package.
    for org, key, version in (
        ("bank", "core-banking-help", 2),
        ("retail", "store-app", 2),
        ("logistics", "rider-app", 1),
    ):
        host = db.scalar(select(Host).where(Host.tenant_id == org, Host.host_key == key))
        pkg = hosts.latest_package(db, org)
        row = packaging_by_version(db, org, version)
        assert host is not None and pkg is not None and row is not None
        hosts.check_deployment(
            db, host, package_version=row.package_version, package_sha256=row.sha256
        )
    db.flush()


def packaging_by_version(db: Session, org: str, version: int):
    from app.models import KnowledgePackage

    return db.scalar(
        select(KnowledgePackage).where(
            KnowledgePackage.tenant_id == org, KnowledgePackage.package_version == version
        )
    )


def _programme(sd: Seeder, org: str, prog: dict[str, Any]) -> None:
    sd.tick(10)
    admin = sd.staff(org)["admin"]
    programmes.create_programme(
        sd.db,
        admin,
        code=prog["code"],
        title=prog["title"],
        summary=prog["summary"],
        lms_note=prog["lms"],
        modules=[
            {
                "code": m["id"],
                "titles": m["title"],
                "minutes": m["minutes"],
                "format": m["format"],
                "object_keys": m["objectKeys"],
                "task_ids": m["taskIds"],
                "scenario_keys": m["scenarioKeys"],
            }
            for m in prog["modules"]
        ],
    )


EGOV_PROGRAMME = {
    "code": "NG-FORMS-01",
    "title": "Citizen e-form help",
    "summary": (
        "Help shown beside each section of the residence certificate form, "
        "for citizens and verification officers."
    ),
    "lms": "Portal help centre · linked from the form",
    "modules": [
        {
            "id": "NG-M1",
            "title": {"en": "Applicant details", "hi": "आवेदक का विवरण"},
            "minutes": 6,
            "format": "In-form help",
            "objectKeys": ["sop-gv-001.filling-the-applicant-details-section"],
            "taskIds": ["T-FORM-APPLICANT"],
            "scenarioKeys": [],
        },
        {
            "id": "NG-M2",
            "title": {"en": "Proof of address", "hi": "पते का प्रमाण"},
            "minutes": 5,
            "format": "In-form help",
            "objectKeys": ["sop-gv-001.attaching-proof-of-address"],
            "taskIds": ["T-FORM-ADDRESS"],
            "scenarioKeys": [],
        },
        {
            "id": "NG-M3",
            "title": {"en": "Reviewing income proof", "hi": "आय प्रमाण की समीक्षा"},
            "minutes": 12,
            "format": "Officer guidance",
            "objectKeys": ["sop-gv-001.reviewing-income-proof-differences"],
            "taskIds": ["T-VERIFY-INCOME"],
            "scenarioKeys": [],
        },
    ],
}

# Hindi demonstration drafts for the two applicant-facing form-help objects. Block order matches
# the English source; codes, units and numbers are kept exactly as in English.
EGOV_HINDI: dict[str, tuple[str, list[str]]] = {
    "sop-gv-001.filling-the-applicant-details-section": (
        "आवेदक का विवरण भरना",
        [
            "अपना पूरा नाम ठीक वैसे ही दर्ज करें जैसा आपके पहचान दस्तावेज़ पर लिखा है।",
            "अपनी जन्म तिथि DD-MM-YYYY प्रारूप में दर्ज करें।",
            "12 अंकों की पहचान संख्या बिना स्पेस के दर्ज करें।",
            "किसी अन्य व्यक्ति का मोबाइल नंबर दर्ज न करें।",
            "यदि पोर्टल वैध पहचान संख्या अस्वीकार करता है, तो सुविधा केंद्र को सूचित करें।",
        ],
    ),
    "sop-gv-001.attaching-proof-of-address": (
        "पते का प्रमाण संलग्न करना",
        [
            "शुरू करने से पहले, अपने पते के प्रमाण की स्कैन की हुई प्रति तैयार रखें।",
            "फ़ॉर्म में दी गई सूची से पते का कोई एक प्रमाण चुनें।",
            "PDF या JPG प्रारूप में 2 MB से अधिक नहीं की स्कैन प्रति अपलोड करें।",
            "जाँच लें कि स्कैन में दिया गया पता आपके द्वारा टाइप किए गए पते से मेल खाता है।",
            "कटा हुआ या अपठनीय दस्तावेज़ अपलोड न करें।",
        ],
    ),
}


# --------------------------------------------------------------------------- activity


def _pick(rng: random.Random, items: list[Any], weights: list[float]) -> Any:
    return rng.choices(items, weights=weights, k=1)[0]


def generate_activity(db: Session, sd: Seeder, seed_value: int = 42) -> None:
    """90 days of synthetic use by 300 frontline workers. Each distinct request is answered
    by the real delivery service; repeats of the same request replay that outcome, so the
    seed stays fast on a remote database without changing what any figure means."""
    rng = random.Random(seed_value)
    settings = get_settings()
    workers: list[dict[str, Any]] = []
    for kind, k in KINDS.items():
        for i in range(k["count"]):
            lang = _pick(rng, [m[0] for m in k["mix"]], [m[1] for m in k["mix"]])
            workers.append(
                {
                    "kind": kind,
                    "org": k["org"],
                    "language": lang,
                    "principal": Principal(
                        user_id=f"w-{kind}-{i + 1:03d}",
                        tenant_id=k["org"],
                        home_org=k["org"],
                        display_name=f"{kind} {i + 1}",
                        roles=("worker",),
                        work_role=k["role"],
                    ),
                }
            )
    scenarios = {s.scenario_key: s for s in db.scalars(select(Scenario).where(Scenario.active))}
    now = utcnow()
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    memo: dict[tuple, Any] = {}
    batch: list[AnalyticsEvent] = []

    def at(day: int) -> Any:
        return today - day * DAY + timedelta(hours=2.5 + rng.random() * 10)

    def flush_batch() -> None:
        if batch:
            db.add_all(batch)
            db.flush()
            batch.clear()

    for day in range(ACTIVITY_DAYS - 1, -1, -1):
        weekday = (today - day * DAY).weekday()
        growth = 0.7 + 0.4 * ((ACTIVITY_DAYS - day) / ACTIVITY_DAYS)
        volume = (0.45 if weekday == 6 else 0.75 if weekday == 5 else 1.0) * growth
        for w in workers:
            kind = w["kind"]
            requests = 0
            while rng.random() < KINDS[kind]["rate"] * volume and requests < 3:
                requests += 1
            for _ in range(requests):
                when = at(day)
                if when > now:
                    continue
                lang = w["language"] if rng.random() < 0.9 else "en"
                options = [
                    o for o in REQUESTS[kind] if "query" not in o[0] or _free_text(kind, lang)
                ]
                chosen = _pick(rng, options, [o[1] for o in options])
                ctx = dict(chosen[0])
                if "query" in ctx:
                    ctx["query"] = rng.choice(_free_text(kind, lang))
                mk = (w["org"], w["principal"].work_role, lang, tuple(sorted(ctx.items())))
                req = C1ContextRequest(
                    contract_version=CONTRACT_VERSION,
                    tenant_id=w["org"],
                    request_id=uuid.uuid4().hex,
                    host_app_id="field-app",
                    host_version="1.4.2",
                    language=lang,
                    **ctx,
                )
                if mk not in memo:
                    memo[mk] = delivery.resolve(db, w["principal"], req, record=False)
                response = memo[mk].model_copy(update={"request_id": req.request_id})
                batch.append(delivery.build_event(w["principal"], req, response, occurred_at=when))
                refs = response.media_refs or []
                if response.outcome.value == "answer" and refs and rng.random() < 0.35:
                    ref = rng.choice(refs)
                    batch.append(
                        AnalyticsEvent(
                            event_id=uuid.uuid4().hex,
                            event_name="media.opened",
                            schema_version=CONTRACT_VERSION,
                            tenant_id=w["org"],
                            actor=pseudonym(w["principal"].user_id),
                            occurred_at=when + timedelta(minutes=1),
                            context={"task_id": ctx.get("task_id"), "media_type": ref.type},
                            task_id=ctx.get("task_id"),
                            media_type=ref.type,
                            object_id=response.object_id,
                            object_version=response.object_version,
                            language=lang,
                            outcome="ok",
                            channel="field-app",
                            synthetic=settings.synthetic_mode,
                        )
                    )
            if len(batch) >= 1500:
                flush_batch()
        # Practice: guided sessions daily; independent checks get more accurate over time.
        for plan in PRACTICE:
            scenario = scenarios.get(plan["key"])
            if scenario is None:
                continue
            learners = [w for w in workers if w["kind"] == plan["kind"]]
            for i in range(plan["per_day"]):
                learner = rng.choice(learners)
                when = at(day)
                if when > now:
                    continue
                independent = i >= plan["per_day"] - max(1, round(plan["per_day"] / 3))
                skill = 0.45 + 0.4 * ((ACTIVITY_DAYS - day) / ACTIVITY_DAYS)
                right, wrong = plan["independent"] if independent else plan["guided"]
                choice = (
                    right
                    if rng.random() < skill + (0 if independent else 0.1)
                    else rng.choice(wrong)
                )
                set_clock_offset(when - now)
                try:
                    practice.attempt(
                        db,
                        learner["principal"],
                        scenario,
                        "independent" if independent else "guided",
                        choice,
                        0 if independent else rng.randint(0, 2),
                        learner["language"],
                    )
                finally:
                    set_clock_offset(timedelta(0))
    flush_batch()


def _free_text(kind: str, language: str) -> list[str]:
    table = FREE_TEXT.get(kind, {})
    return table.get(language) or table.get("en") or []


def main() -> None:
    from app.core.db import session_scope
    from app.main import init_db

    if get_settings().environment != "production":
        init_db()
    with session_scope() as db:
        print("seeded" if seed_if_empty(db) else "database already has users; nothing to do")


if __name__ == "__main__":
    main()
