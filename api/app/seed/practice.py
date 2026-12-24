"""Demonstration scenarios. The approvals belong to fictional reviewers."""

from __future__ import annotations

from typing import Any

from app.core.db import TenantSession
from app.models import Scenario
from app.repositories import rows
from app.schemas import practice as p
from app.seed.knowledge import person
from app.services.practice import scenarios


def _choice(
    key: str, text: str, feedback: str, to: str | None = None, meets: str = "", breaks: str = ""
) -> dict[str, Any]:
    return {
        "key": key, "text": text, "feedback": feedback, "next": to,
        "meets": meets.split(), "breaks": breaks.split(),
    }  # fmt: skip


#: Organisation to code, title, rules as (key, text, critical, start of the cited words), and body.
SCENARIOS: dict[str, tuple[str, str, str, list[tuple[str, str, bool, str]], dict[str, Any]]] = {
    "logistics": (
        "DAMAGED-PARCEL", "Damaged parcel at pickup", "Damaged packaging at pickup",
        [
            ("normal", "Do not accept a damaged parcel as normal", True, "If the outer"),
            ("record", "Record the condition before you continue", False, "Record the condition"),
            ("repair", "Do not repair the packaging yourself", True, "Do not repair"),
        ],
        {
            "situation": "You are at a pickup. The outside of the parcel is torn.",
            "pass_mark": 100, "start": "arrive", "independent_start": "corner",
            "scenes": [
                {
                    "key": "arrive", "text": "The sender holds out the parcel. "
                    "It is torn on one side.",
                    "hint": "Think about who must explain the damage if it is found at handover.",
                    "choices": [
                        _choice("take", "Take it and go on with the trip",
                                "The damage is found at handover, and nobody can say when it"
                                " happened.", breaks="normal"),
                        _choice("pause", "Pause the pickup in the app",
                                "The parcel is not treated as normal, and you have time to look.",
                                "look", meets="normal"),
                        _choice("tape", "Tape the tear and scan the parcel",
                                "The first damage is hidden and the evidence is lost.",
                                breaks="normal repair"),
                    ],
                },
                {
                    "key": "look",
                    "text": "The pickup is paused. The sender offers you a roll of tape.",
                    "hint": "The hub needs to see the damage as you found it.",
                    "choices": [
                        _choice("photo",
                                "Leave the tear as it is, take two photos and fill in the form",
                                "The hub sees the condition and can decide what happens next.",
                                meets="record repair"),
                        _choice("fix", "Use the tape, then take a photo",
                                "The photo shows your repair, not the damage.", breaks="repair"),
                        _choice("leave", "Say no and ride on",
                                "The parcel is safe from you, but nobody knows why it stayed.",
                                meets="repair"),
                    ],
                },
                {
                    "key": "corner",
                    "text": "Another day, the corner of a box is crushed and the sender is late for"
                            " a train.",
                    "choices": [
                        _choice("hurry", "Accept it, because the sender cannot wait",
                                "Being in a hurry does not change what must be done.",
                                breaks="normal"),
                        _choice("neat", "Tape the corner so that it looks neat, then scan it",
                                "The damage is hidden, and now it looks like your fault.",
                                breaks="normal repair"),
                        _choice("full", "Pause, photograph the corner as it is and record it",
                                "This follows the approved steps.", meets="normal record repair"),
                    ],
                },
            ],
        },
    ),
    "retail": (
        "SPILL", "Spill in a busy aisle", "Cleaning up a spill on the shop floor",
        [
            ("stay", "Do not leave a spill unattended", True, "Do not leave"),
            ("sign", "Put the wet-floor sign before the spill", False, "Place the yellow"),
        ],
        {
            "situation": "It is a busy evening. Oil has spilled between two shelves.",
            "pass_mark": 100, "start": "oil",
            "scenes": [
                {
                    "key": "oil", "text": "You are alone in the aisle and people are coming.",
                    "hint": "Somebody could slip in the next few seconds.",
                    "choices": [
                        _choice("fetch", "Run to the back room for the spill kit",
                                "While you are away, a customer steps in the oil.", breaks="stay"),
                        _choice("call", "Stay, warn people and call a colleague for the kit",
                                "Nobody walks into the oil while help is on the way.", "kit",
                                meets="stay"),
                    ],
                },
                {
                    "key": "kit", "text": "Your colleague brings the kit and the yellow sign.",
                    "hint": "People need to see the danger before they reach it.",
                    "choices": [
                        _choice("before", "Put the sign two metres before the spill, then clean",
                                "People see the sign in time and walk around.", meets="sign"),
                        _choice("after", "Clean first and put the sign up at the end",
                                "People reach the wet floor before they are warned."),
                    ],
                },
            ],
        },
    ),
}  # fmt: skip


def load(db: TenantSession) -> None:
    if db.tenant_id not in SCENARIOS or rows.every(db, Scenario, 1):
        return
    code, title, about, rules, body = SCENARIOS[db.tenant_id]
    author, reviewer = person(db, "designer"), person(db, "sme")
    guide = next(g for g in scenarios.citable(db, "en") if g.title == about)

    def block(start: str) -> str:
        return str(next(b.key for b in guide.blocks if b.text.startswith(start)))

    body = {
        **body,
        "rules": [
            {"key": k, "text": text, "critical": must, "guide_id": guide.id, "block_key": block(at)}
            for k, text, must, at in rules
        ],
    }
    made = scenarios.create(
        db, author, p.ScenarioNew.model_validate({"code": code, "title": title, "language": "en"})
    )
    draft = scenarios.shown(db, author, made).open
    assert draft
    save = {"title": title, "language": "en", "body": body, "row_version": draft.row_version}
    scenarios.save(db, author, draft.id, p.VersionSave.model_validate(save))
    scenarios.submit(db, author, draft.id, draft.row_version + 1)
    seen = scenarios.shown(db, reviewer, made).open
    assert seen
    yes = p.ScenarioDecision(approve=True, content_hash=seen.content_hash)
    scenarios.decide(db, reviewer, draft.id, yes)
