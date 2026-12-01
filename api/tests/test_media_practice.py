"""AP-02 controlled multimedia and AP-03 practice with an unseen independent variant."""

from __future__ import annotations

import pytest
from sqlalchemy import select

from app.core.errors import Forbidden, InvalidState, ValidationFailed
from app.models import MediaAsset, MediaState, MediaType, Scenario, ScenarioAttempt
from app.services import governance, media, practice
from app.services.media import _pptx_text
from app.services.storage import read_bytes
from tests.conftest import CONVEYOR, DAMAGED, PICKUP, principal, version_of


def test_slide_is_bound_to_version_and_language_and_verified(seeded):
    version = version_of(seeded, PICKUP, "published")
    variant = version.variant("kn")
    slide = media.create_slide(seeded, principal(seeded, "asha.author"), version, variant)
    assert slide.object_version_hash == version.content_hash
    assert slide.language_variant_id == variant.id
    assert slide.verification["rendered_text_matches"] is True
    text = _pptx_text(read_bytes(slide.storage_path))
    assert all(b["text"] in text for b in variant.blocks)
    assert f"v{version.version}" in text


def test_media_needs_a_different_approver(seeded):
    author = principal(seeded, "asha.author")
    version = version_of(seeded, DAMAGED, "published")
    slide = media.create_slide(seeded, author, version, version.variant("kn"))
    with pytest.raises(Forbidden):
        media.approve_media(seeded, author, slide)  # authors lack media approval
    sme = principal(seeded, "vikram.sme")
    own = media.create_slide(seeded, sme, version, version.variant("en"))
    with pytest.raises(Forbidden):
        media.approve_media(seeded, sme, own)


def test_withdrawn_version_media_is_stale_and_cannot_be_approved(seeded):
    author, sme = principal(seeded, "asha.author"), principal(seeded, "vikram.sme")
    version = version_of(seeded, DAMAGED, "published")
    draft = media.create_slide(seeded, author, version, version.variant("en"))
    governance.withdraw_version(seeded, sme, version, "test")
    seeded.flush()
    seeded.expire(draft)
    assert draft.stale
    with pytest.raises(InvalidState):
        media.approve_media(seeded, sme, draft)


def test_annotated_diagram_keeps_source_image_and_separate_label_layer(seeded):
    version = version_of(seeded, CONVEYOR, "published")
    diagram = seeded.scalar(
        select(MediaAsset).where(
            MediaAsset.version_id == version.id,
            MediaAsset.media_type == MediaType.ANNOTATED_DIAGRAM,
        )
    )
    figure = seeded.get(MediaAsset, diagram.source_figure_id)
    svg = read_bytes(diagram.storage_path).decode()
    assert 'id="labels"' in svg and "EST-1" in svg and version.content_hash in svg
    assert diagram.verification["source_figure_sha256"] == figure.sha256
    with pytest.raises(ValidationFailed):
        media.annotate_figure(
            seeded,
            principal(seeded, "asha.author"),
            version,
            version.variant("en"),
            figure,
            [{"x": 10, "y": 10, "label": "Guard G-3", "source_label": "Guard G-2"}],
        )


def test_narration_binds_recording_to_exact_script(seeded):
    version = version_of(seeded, PICKUP, "published")
    variant = version.variant("en")
    item = media.attach_narration(
        seeded,
        principal(seeded, "asha.author"),
        version,
        variant,
        filename="pickup.wav",
        data=b"RIFF0000WAVEfmt ",
        rights_id="VOICE-001",
        license_note="Swift staff recording",
    )
    assert item.script_text.splitlines()[0] == variant.title
    assert all(b["text"] in item.script_text for b in variant.blocks)
    with pytest.raises(ValidationFailed):
        media.attach_narration(
            seeded,
            principal(seeded, "asha.author"),
            version,
            variant,
            filename="pickup.exe",
            data=b"x",
            rights_id="V",
            license_note="",
        )


def test_svg_with_script_is_rejected(seeded):
    version = version_of(seeded, CONVEYOR, "published")
    with pytest.raises(ValidationFailed):
        media.import_source_figure(
            seeded,
            principal(seeded, "asha.author"),
            version,
            filename="x.svg",
            data=b"<svg><script>alert(1)</script></svg>",
            rights_id="R",
            license_note="",
        )


def test_worker_cannot_open_unapproved_media(seeded):
    version = version_of(seeded, PICKUP, "published")
    draft = media.create_slide(
        seeded, principal(seeded, "asha.author"), version, version.variant("en")
    )
    worker = principal(seeded, "arjun.rider")
    assert draft.state == MediaState.DRAFT
    assert not media.can_view_file(worker, draft, version)


# ---------------------------------------------------------------------------- practice


def _scenario(db):
    return db.scalar(select(Scenario))


def test_assisted_and_independent_attempts_are_recorded_separately(seeded):
    rider = principal(seeded, "arjun.rider")
    scenario = _scenario(seeded)
    guided = practice.attempt(seeded, rider, scenario, "guided", "B", hints_used=1)
    independent = practice.attempt(seeded, rider, scenario, "independent", "Y")
    assert guided["mode"] == "assisted" and guided["correct"] is True
    assert independent["mode"] == "independent" and independent["correct"] is False
    assert guided["approved_guidance"]["title"] == "Damaged packaging at pickup"
    modes = {row.mode.value for row in seeded.scalars(select(ScenarioAttempt))}
    assert modes == {"assisted", "independent"}


def test_scoring_is_deterministic(seeded):
    rider = principal(seeded, "arjun.rider")
    scenario = _scenario(seeded)
    results = {
        str(practice.attempt(seeded, rider, scenario, "independent", "W")["rule_results"])
        for _ in range(5)
    }
    assert len(results) == 1


def test_learner_view_hides_answers(seeded):
    view = practice.public_view(_scenario(seeded), "independent")
    assert view["hints"] == []
    assert all(set(c) == {"id", "label"} for c in view["choices"])


def test_hints_are_not_allowed_in_independent_assessment(seeded):
    with pytest.raises(ValidationFailed):
        practice.attempt(
            seeded,
            principal(seeded, "arjun.rider"),
            _scenario(seeded),
            "independent",
            "Z",
            hints_used=1,
        )


def test_scenario_definition_is_validated(seeded):
    with pytest.raises(Exception, match="unseen variation"):
        practice.ScenarioDefinition.model_validate(
            {
                "situation": "s",
                "rules": [{"id": "R1", "description": "d"}],
                "guided": {
                    "prompt": "same",
                    "choices": [
                        {
                            "id": "a",
                            "label": "a",
                            "consequence": "c",
                            "feedback": "f",
                            "rule_results": {"R1": True},
                        },
                        {
                            "id": "b",
                            "label": "b",
                            "consequence": "c",
                            "feedback": "f",
                            "rule_results": {"R1": False},
                        },
                    ],
                },
                "independent": {
                    "prompt": "same",
                    "choices": [
                        {
                            "id": "a",
                            "label": "a",
                            "consequence": "c",
                            "feedback": "f",
                            "rule_results": {"R1": True},
                        },
                        {
                            "id": "b",
                            "label": "b",
                            "consequence": "c",
                            "feedback": "f",
                            "rule_results": {"R1": False},
                        },
                    ],
                },
            }
        )


def test_localized_media_needs_bilingual_sign_off(seeded):
    author, sme = principal(seeded, "asha.author"), principal(seeded, "vikram.sme")
    bilingual = principal(seeded, "kavya.bilingual")
    version = version_of(seeded, DAMAGED, "published")
    kn_slide = media.create_slide(seeded, author, version, version.variant("kn"))
    with pytest.raises(Forbidden, match="bilingual"):
        media.approve_media(seeded, sme, kn_slide)
    media.approve_media(seeded, bilingual, kn_slide)
    assert kn_slide.state == MediaState.APPROVED
    en_slide = media.create_slide(seeded, author, version, version.variant("en"))
    with pytest.raises(Forbidden):
        media.approve_media(seeded, bilingual, en_slide)
    media.approve_media(seeded, sme, en_slide)
