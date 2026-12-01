"""Controlled multimedia production (shared capability, CN §8).

Every output is generated from approved fields only, carries the object-version hash
(and language-version id where language-specific), is verified against the approved
text, and becomes stale when its source version changes. Nothing here is generated
by a model.
"""

from __future__ import annotations

import base64
import io
import struct
from pathlib import PurePath
from typing import Any
from xml.sax.saxutils import escape

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.util import Pt
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import Forbidden, InvalidState, NotFound, ValidationFailed
from app.core.security import Capability, Principal
from app.models import (
    LanguageVariant,
    MediaAsset,
    MediaState,
    MediaType,
    ObjectVersion,
    VariantState,
    VersionState,
    utcnow,
)
from app.services import storage
from app.services.common import audit
from app.services.governance import require
from app.services.indic import LANGUAGE_NAMES, missing_protected_terms

AUDIO_TYPES = {
    ".mp3": "audio/mpeg",
    ".wav": "audio/wav",
    ".ogg": "audio/ogg",
    ".m4a": "audio/mp4",
    ".webm": "audio/webm",
}
IMAGE_TYPES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".svg": "image/svg+xml",
}
BLOCK_LABELS = {
    "en": {
        "step": "",
        "warning": "Warning",
        "prohibition": "Do not",
        "condition": "Before you start",
        "exception": "Exception",
        "escalation": "Escalate",
        "note": "Note",
    },
    "kn": {
        "step": "",
        "warning": "ಎಚ್ಚರಿಕೆ",
        "prohibition": "ಮಾಡಬೇಡಿ",
        "condition": "ಪ್ರಾರಂಭಿಸುವ ಮೊದಲು",
        "exception": "ವಿನಾಯಿತಿ",
        "escalation": "ಮೇಲಧಿಕಾರಿಗೆ ತಿಳಿಸಿ",
        "note": "ಸೂಚನೆ",
    },
    "ta": {
        "step": "",
        "warning": "எச்சரிக்கை",
        "prohibition": "செய்யக்கூடாது",
        "condition": "தொடங்கும் முன்",
        "exception": "விதிவிலக்கு",
        "escalation": "மேலதிகாரிக்குத் தெரிவிக்கவும்",
        "note": "குறிப்பு",
    },
    "te": {
        "step": "",
        "warning": "హెచ్చరిక",
        "prohibition": "చేయవద్దు",
        "condition": "ప్రారంభించే ముందు",
        "exception": "మినహాయింపు",
        "escalation": "పై అధికారికి తెలియజేయండి",
        "note": "గమనిక",
    },
    "hi": {
        "step": "",
        "warning": "चेतावनी",
        "prohibition": "ऐसा न करें",
        "condition": "शुरू करने से पहले",
        "exception": "अपवाद",
        "escalation": "वरिष्ठ को सूचित करें",
        "note": "नोट",
    },
    "ml": {
        "step": "",
        "warning": "മുന്നറിയിപ്പ്",
        "prohibition": "ചെയ്യരുത്",
        "condition": "തുടങ്ങുന്നതിന് മുമ്പ്",
        "exception": "ഒഴിവാക്കൽ",
        "escalation": "മേലധികാരിയെ അറിയിക്കുക",
        "note": "കുറിപ്പ്",
    },
    "mr": {
        "step": "",
        "warning": "इशारा",
        "prohibition": "हे करू नका",
        "condition": "सुरू करण्यापूर्वी",
        "exception": "अपवाद",
        "escalation": "वरिष्ठांना कळवा",
        "note": "टीप",
    },
    "bn": {
        "step": "",
        "warning": "সতর্কতা",
        "prohibition": "করবেন না",
        "condition": "শুরু করার আগে",
        "exception": "ব্যতিক্রম",
        "escalation": "ঊর্ধ্বতনকে জানান",
        "note": "নোট",
    },
}
FONT_FOR = {
    "kn": "Noto Sans Kannada",
    "hi": "Noto Sans Devanagari",
    "mr": "Noto Sans Devanagari",
    "ta": "Noto Sans Tamil",
    "te": "Noto Sans Telugu",
    "ml": "Noto Sans Malayalam",
    "bn": "Noto Sans Bengali",
}


def _require_publishable(version: ObjectVersion, variant: LanguageVariant | None) -> None:
    if version.state != VersionState.PUBLISHED or not version.content_hash:
        raise InvalidState("Media can only be produced from a published version")
    if variant is not None and variant.state != VariantState.APPROVED:
        raise InvalidState("Media can only be produced from an approved language variant")


def _labels(language: str) -> dict[str, str]:
    return BLOCK_LABELS.get(language, BLOCK_LABELS["en"])


def _store(
    db: Session,
    principal: Principal,
    version: ObjectVersion,
    variant: LanguageVariant | None,
    *,
    media_type: MediaType,
    title: str,
    data: bytes,
    ext: str,
    mime: str,
    rights_id: str,
    license_note: str,
    **extra: Any,
) -> MediaAsset:
    rel, digest = storage.save_bytes(principal.tenant_id, "media", data, ext)
    media = MediaAsset(
        tenant_id=principal.tenant_id,
        version_id=version.id,
        language_variant_id=variant.id if variant else None,
        media_type=media_type,
        title=title,
        object_version_hash=version.content_hash or "",
        language_content_hash=variant.content_hash if variant else None,
        rights_id=rights_id,
        license_note=license_note,
        storage_path=rel,
        mime_type=mime,
        sha256=digest,
        size_bytes=len(data),
        created_by=principal.user_id,
        **extra,
    )
    db.add(media)
    db.flush()
    audit(
        db,
        actor=principal,
        tenant_id=principal.tenant_id,
        action="media.created",
        entity_type="media",
        entity_id=media.id,
        media_type=media_type.value,
        version_id=version.id,
        language=variant.language if variant else None,
        sha256=digest,
    )
    return media


# ----------------------------------------------------------------------------- slides


def _pptx_text(data: bytes) -> str:
    prs = Presentation(io.BytesIO(data))
    parts: list[str] = []
    for slide in prs.slides:
        for shape in slide.shapes:
            if shape.has_text_frame:
                parts.extend(p.text for p in shape.text_frame.paragraphs)
    return "\n".join(parts)


def render_slide(version: ObjectVersion, variant: LanguageVariant) -> bytes:
    template = get_settings().slide_template
    prs = Presentation(str(template)) if template else Presentation()
    layout = prs.slide_layouts[1] if len(prs.slide_layouts) > 1 else prs.slide_layouts[0]
    slide = prs.slides.add_slide(layout)
    font = FONT_FOR.get(variant.language)
    labels = _labels(variant.language)

    title_shape = slide.shapes.title
    if title_shape is not None:
        title_shape.text = variant.title
        if font:
            for run in title_shape.text_frame.paragraphs[0].runs:
                run.font.name = font
    body = next((s for s in slide.placeholders if s.placeholder_format.idx == 1), None)
    if body is None:
        body = slide.shapes.add_textbox(Pt(40), Pt(120), Pt(640), Pt(360))
    frame = body.text_frame
    frame.clear()
    first = True
    for block in sorted(variant.blocks, key=lambda b: b["order"]):
        para = frame.paragraphs[0] if first else frame.add_paragraph()
        first = False
        label = labels.get(block["type"], "")
        if label:
            lab = para.add_run()
            lab.text = f"{label}: "
            lab.font.bold = True
            if block["type"] in ("warning", "prohibition", "escalation"):
                lab.font.color.rgb = RGBColor(0xB4, 0x23, 0x18)
            if font:
                lab.font.name = font
        run = para.add_run()
        run.text = block["text"]
        run.font.size = Pt(18)
        if font:
            run.font.name = font
    footer = slide.shapes.add_textbox(Pt(40), Pt(500), Pt(640), Pt(30)).text_frame
    effective = version.effective_from.date().isoformat() if version.effective_from else "-"
    footer.text = (
        f"{version.knowledge_object.object_key} · v{version.version} · "
        f"{LANGUAGE_NAMES.get(variant.language, variant.language)} · "
        f"effective {effective} · approved content, do not edit"
    )
    footer.paragraphs[0].runs[0].font.size = Pt(10)
    buffer = io.BytesIO()
    prs.save(buffer)
    return buffer.getvalue()


def create_slide(
    db: Session, principal: Principal, version: ObjectVersion, variant: LanguageVariant
) -> MediaAsset:
    require(principal, Capability.MEDIA_PRODUCE)
    _require_publishable(version, variant)
    data = render_slide(version, variant)
    rendered = _pptx_text(data)
    missing = [b["id"] for b in variant.blocks if b["text"] not in rendered]
    verification = {
        "rendered_text_matches": not missing,
        "missing_blocks": missing,
        "checked_at": utcnow().isoformat(),
        "font": FONT_FOR.get(variant.language),
    }
    if missing:
        raise ValidationFailed(
            "Rendered slide does not contain the approved text", details=verification
        )
    return _store(
        db,
        principal,
        version,
        variant,
        media_type=MediaType.SLIDE,
        title=f"{variant.title} — slide",
        data=data,
        ext=".pptx",
        mime="application/vnd.openxmlformats-officedocument.presentationml.presentation",
        rights_id="swift-template",
        license_note="Generated from approved text",
        verification=verification,
    )


# ----------------------------------------------------------------------------- narration


def narration_script(variant: LanguageVariant) -> str:
    labels = _labels(variant.language)
    lines = [variant.title]
    for block in sorted(variant.blocks, key=lambda b: b["order"]):
        label = labels.get(block["type"], "")
        lines.append(f"{label}: {block['text']}" if label else block["text"])
    return "\n".join(lines)


def attach_narration(
    db: Session,
    principal: Principal,
    version: ObjectVersion,
    variant: LanguageVariant,
    *,
    filename: str,
    data: bytes,
    rights_id: str,
    license_note: str,
) -> MediaAsset:
    """Bind a human recording (alternative Q-5b) to the exact approved script."""
    require(principal, Capability.MEDIA_PRODUCE)
    _require_publishable(version, variant)
    ext = PurePath(filename).suffix.lower()
    if ext not in AUDIO_TYPES:
        raise ValidationFailed(f"Unsupported audio type '{ext}'")
    if not data:
        raise ValidationFailed("Audio file is empty")
    if not rights_id.strip():
        raise ValidationFailed("A voice rights / licence id is required")
    script = narration_script(variant)
    return _store(
        db,
        principal,
        version,
        variant,
        media_type=MediaType.NARRATION,
        title=f"{variant.title} — narration",
        data=data,
        ext=ext,
        mime=AUDIO_TYPES[ext],
        rights_id=rights_id.strip(),
        license_note=license_note,
        script_text=script,
        verification={
            "script_bound": True,
            "listening_qa": "required before approval",
            "protected_terms_note": "reviewer confirms codes, units and "
            "hazard words are pronounced exactly",
        },
    )


# ----------------------------------------------------------------------------- diagrams


def _image_size(data: bytes, ext: str) -> tuple[int, int]:
    if ext == ".png" and data[:8] == b"\x89PNG\r\n\x1a\n":
        width, height = struct.unpack(">II", data[16:24])
        return width, height
    if ext in (".jpg", ".jpeg"):
        idx = 2
        while idx < len(data) - 9:
            if data[idx] != 0xFF:
                idx += 1
                continue
            marker = data[idx + 1]
            if marker in (0xC0, 0xC1, 0xC2):
                height, width = struct.unpack(">HH", data[idx + 5 : idx + 9])
                return width, height
            idx += 2 + struct.unpack(">H", data[idx + 2 : idx + 4])[0]
    return 800, 600


def import_source_figure(
    db: Session,
    principal: Principal,
    version: ObjectVersion,
    *,
    filename: str,
    data: bytes,
    rights_id: str,
    license_note: str,
) -> MediaAsset:
    """Import the approved source diagram unchanged. No diagram is ever generated."""
    require(principal, Capability.MEDIA_PRODUCE)
    _require_publishable(version, None)
    ext = PurePath(filename).suffix.lower()
    if ext not in IMAGE_TYPES:
        raise ValidationFailed(f"Unsupported image type '{ext}'")
    if ext == ".svg" and (b"<script" in data.lower() or b"javascript:" in data.lower()):
        raise ValidationFailed("SVG contains script content")
    if not rights_id.strip():
        raise ValidationFailed("An image rights / licence id is required")
    width, height = _image_size(data, ext)
    return _store(
        db,
        principal,
        version,
        None,
        media_type=MediaType.SOURCE_FIGURE,
        title=PurePath(filename).stem,
        data=data,
        ext=ext,
        mime=IMAGE_TYPES[ext],
        rights_id=rights_id.strip(),
        license_note=license_note,
        verification={"width": width, "height": height, "unaltered_source": True},
    )


def annotate_figure(
    db: Session,
    principal: Principal,
    version: ObjectVersion,
    variant: LanguageVariant,
    figure: MediaAsset,
    annotations: list[dict[str, Any]],
) -> MediaAsset:
    """Overlay approved labels on the unaltered source figure as a separate SVG layer."""
    require(principal, Capability.MEDIA_PRODUCE)
    _require_publishable(version, variant)
    if figure.media_type != MediaType.SOURCE_FIGURE or figure.version_id != version.id:
        raise ValidationFailed("Annotations must use a source figure of the same version")
    if not annotations:
        raise ValidationFailed("At least one annotation is required")
    cleaned: list[dict[str, Any]] = []
    for i, ann in enumerate(annotations, start=1):
        try:
            x, y = float(ann["x"]), float(ann["y"])
            label = str(ann["label"]).strip()
        except (KeyError, TypeError, ValueError) as exc:
            raise ValidationFailed(f"Annotation {i} needs x, y and label") from exc
        if not (0 <= x <= 100 and 0 <= y <= 100) or not label:
            raise ValidationFailed(f"Annotation {i}: x and y are percentages, label is required")
        reference = str(ann.get("source_label") or label)
        missing = missing_protected_terms(reference, label)
        if missing:
            raise ValidationFailed(f"Annotation {i} altered protected terms: {missing}")
        cleaned.append({"n": i, "x": x, "y": y, "label": label, "source_label": reference})

    image = storage.read_bytes(figure.storage_path)
    width = int(figure.verification.get("width", 800))
    height = int(figure.verification.get("height", 600))
    font = FONT_FOR.get(variant.language, "Noto Sans")
    href = f"data:{figure.mime_type};base64,{base64.b64encode(image).decode('ascii')}"
    items = []
    for ann in cleaned:
        cx, cy = ann["x"] * width / 100, ann["y"] * height / 100
        items.append(
            f'<g class="annotation"><circle cx="{cx:.1f}" cy="{cy:.1f}" r="14" fill="#0f5e5a"/>'
            f'<text x="{cx:.1f}" y="{cy + 5:.1f}" text-anchor="middle" fill="#fff" '
            f'font-size="14" font-weight="700">{ann["n"]}</text>'
            f'<text x="{cx + 20:.1f}" y="{cy + 5:.1f}" fill="#10201f" font-size="16" '
            f'paint-order="stroke" stroke="#fff" stroke-width="4">{escape(ann["label"])}</text></g>'
        )
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" '
        f'width="{width}" height="{height}" font-family="{escape(font)}, sans-serif">'
        f"<title>{escape(variant.title)}</title>"
        f'<image href="{href}" width="{width}" height="{height}"/>'
        f'<g id="labels" data-language="{escape(variant.language)}" '
        f'data-version-hash="{version.content_hash}">{"".join(items)}</g></svg>'
    ).encode()
    return _store(
        db,
        principal,
        version,
        variant,
        media_type=MediaType.ANNOTATED_DIAGRAM,
        title=f"{variant.title} — annotated diagram",
        data=svg,
        ext=".svg",
        mime="image/svg+xml",
        rights_id=figure.rights_id,
        license_note=figure.license_note,
        annotations=cleaned,
        source_figure_id=figure.id,
        verification={"source_figure_sha256": figure.sha256, "labels_layer_separate": True},
    )


# ----------------------------------------------------------------------------- approval


def approval_capability(db: Session, media: MediaAsset) -> Capability:
    """Localized media needs a bilingual reviewer; source-language media needs an SME."""
    if media.language_variant_id:
        variant = db.get(LanguageVariant, media.language_variant_id)
        if variant is not None and not variant.is_source:
            return Capability.LANGUAGE_APPROVE
    return Capability.MEDIA_APPROVE


def approve_media(
    db: Session, principal: Principal, media: MediaAsset, note: str = ""
) -> MediaAsset:
    required = approval_capability(db, media)
    if not principal.can(required):
        raise Forbidden(
            "Localized media must be signed off by a bilingual reviewer"
            if required is Capability.LANGUAGE_APPROVE
            else "Media must be approved by an SME reviewer"
        )
    if media.state != MediaState.DRAFT:
        raise InvalidState("Media is not awaiting approval")
    if media.stale:
        raise InvalidState("Stale media cannot be approved; regenerate from the current version")
    if media.created_by == principal.user_id:
        raise Forbidden(
            "Media must be approved by someone other than its producer", code="self_approval"
        )
    version = db.get(ObjectVersion, media.version_id)
    if (
        version is None
        or version.content_hash != media.object_version_hash
        or version.state != VersionState.PUBLISHED
    ):
        raise InvalidState("Media no longer matches a published version")
    media.state = MediaState.APPROVED
    media.approved_by = principal.user_id
    media.approved_at = utcnow()
    audit(
        db,
        actor=principal,
        tenant_id=principal.tenant_id,
        action="media.approved",
        entity_type="media",
        entity_id=media.id,
        note=note,
        sign_off=required.value,
    )
    return media


def reject_media(db: Session, principal: Principal, media: MediaAsset, reason: str) -> MediaAsset:
    require(principal, approval_capability(db, media))
    if media.state != MediaState.DRAFT:
        raise InvalidState("Media is not awaiting approval")
    media.state = MediaState.REJECTED
    audit(
        db,
        actor=principal,
        tenant_id=principal.tenant_id,
        action="media.rejected",
        entity_type="media",
        entity_id=media.id,
        reason=reason,
    )
    return media


def get_media(db: Session, tenant_id: str, media_id: str) -> MediaAsset:
    media = db.get(MediaAsset, media_id)
    if media is None or media.tenant_id != tenant_id:
        raise NotFound("Media not found")
    return media


def list_media(db: Session, tenant_id: str, version_id: str) -> list[MediaAsset]:
    return list(
        db.scalars(
            select(MediaAsset)
            .where(MediaAsset.tenant_id == tenant_id, MediaAsset.version_id == version_id)
            .order_by(MediaAsset.created_at)
        ).all()
    )


def can_view_file(principal: Principal, media: MediaAsset, version: ObjectVersion) -> bool:
    if principal.can(Capability.KNOWLEDGE_READ):
        return True  # staff reviewing drafts
    if media.state != MediaState.APPROVED or media.stale or version.state != VersionState.PUBLISHED:
        return False
    if version.distribution_class and version.distribution_class.value == "general":
        return True
    return bool(
        principal.work_role and principal.work_role in version.applicability.get("roles", [])
    )
