"""Reference verifier for signed content packages (Model A). Needs only ``cryptography``.

Copy it as it is. Every check matters: a package is used only when all of them pass, and it is
checked again each time it is opened, because it expires.
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import zipfile
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

FORMAT = "swift-package/1"
MAX_FILES = 3000
MAX_BYTES = 100 * 1024 * 1024
LISTS = {
    "task_id": "task_ids",
    "situation_code": "situation_codes",
    "equipment_model": "equipment_models",
    "asset_id": "asset_ids",
    "zone_id": "zone_ids",
    "workflow_state": "workflow_states",
    "screen_id": "screen_ids",
}
EQUIPMENT = ("equipment_model", "asset_id")


class PackageError(Exception):
    """The package must not be used. ``code`` says why."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class Package:
    manifest: dict[str, Any]
    guides: list[dict[str, Any]]

    @property
    def id(self) -> str:
        return str(self.manifest["package_id"])

    def find(self, language: str, **context: str) -> dict[str, Any]:
        """The one guide for these exact keys, or a reason. Never a near match."""
        given = {k: v.casefold() for k, v in context.items() if v}
        if not given or given.keys() - LISTS.keys():
            return _none("AMBIGUOUS_CONTEXT", "missing_context")
        score = {g["guide"]: _score(_listed(g), given) for g in self.guides}
        best = max(score.values(), default=0)
        if not best:
            return _none("NO_APPROVED_MATCH", "no_applicable_object")
        fitting = [g for g in self.guides if score[g["guide"]] == best]
        # A guide for one situation or machine answers only when that is named.
        fitting = [g for g in fitting if not _unnamed(_listed(g), given)]
        if not fitting:
            return _none("AMBIGUOUS_CONTEXT", "missing_context")
        if len({g["guide"] for g in fitting}) > 1:
            return _none("AMBIGUOUS_CONTEXT", "several_objects_apply")
        for g in fitting:
            if g["language"] == language:
                answer: dict[str, Any] = g["answer"]
                return answer
        out = _none("LANGUAGE_NOT_APPROVED", "language_not_approved")
        return out | {"available_languages": sorted(g["language"] for g in fitting)}


def _none(reason: str, detail: str) -> dict[str, Any]:
    outcome = "need_context" if reason == "AMBIGUOUS_CONTEXT" else "abstain"
    return {"outcome": outcome, "reason": reason, "reason_detail": detail, "title": None}


def _listed(guide: dict[str, Any]) -> dict[str, set[str]]:
    return {k: {x.casefold() for x in guide["context"].get(n, [])} for k, n in LISTS.items()}


def _score(has: dict[str, set[str]], given: dict[str, str]) -> int:
    """How many keys are right. Zero when the guide is about something else."""
    if any(has[k] and v not in has[k] for k, v in given.items()):
        return 0
    if "situation_code" in given and not has["situation_code"]:
        return 0
    named = [k for k in EQUIPMENT if k in given]
    if named and any(has[k] for k in EQUIPMENT) and not any(given[k] in has[k] for k in named):
        return 0
    return sum(v in has[k] for k, v in given.items())


def _unnamed(has: dict[str, set[str]], given: dict[str, str]) -> bool:
    machine = any(has[k] for k in EQUIPMENT) and not any(k in given for k in EQUIPMENT)
    return machine or bool(has["situation_code"] and "situation_code" not in given)


def open_package(
    data: bytes, trusted: dict[str, str], tenant: str, now: datetime | None = None
) -> Package:
    """``trusted`` maps key ids to base64 public keys that you got from Swift beforehand.

    Never take a key from the package itself: anyone can sign a package with a key of their own."""
    now = now or datetime.now(UTC)
    files = _read(data)
    signed, signature = files.pop("manifest.json", b""), files.pop("manifest.sig", b"")
    try:
        manifest = json.loads(signed)
        key = base64.b64decode(trusted[manifest["key_id"]], validate=True)
        Ed25519PublicKey.from_public_bytes(key).verify(signature, signed)
    except KeyError as exc:
        raise PackageError("unknown_key") from exc
    except InvalidSignature as exc:
        raise PackageError("bad_signature") from exc
    except (ValueError, TypeError) as exc:
        raise PackageError("damaged") from exc
    if manifest["format"] != FORMAT:
        raise PackageError("unknown_format")
    if manifest["tenant_id"] != tenant:
        raise PackageError("other_organisation")
    if now >= datetime.fromisoformat(manifest["expires_at"]):
        raise PackageError("expired")
    if now + timedelta(minutes=5) < datetime.fromisoformat(manifest["issued_at"]):
        raise PackageError("clock_wrong")  # a clock that runs behind would hide the expiry
    listed = {f["path"]: f["sha256"] for f in manifest["files"]}
    if listed.keys() != files.keys():
        raise PackageError("files_changed")
    for path, content in files.items():
        if hashlib.sha256(content).hexdigest() != listed[path]:
            raise PackageError("files_changed")
    return Package(manifest, [json.loads(c) for c in files.values()])


def _read(data: bytes) -> dict[str, bytes]:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            infos = z.infolist()
            names = [i.filename for i in infos]
            if len(infos) > MAX_FILES or sum(i.file_size for i in infos) > MAX_BYTES:
                raise PackageError("too_large")
            if len(set(names)) != len(names):
                raise PackageError("files_changed")
            return {i.filename: z.read(i) for i in infos}
    except (zipfile.BadZipFile, NotImplementedError, RuntimeError, EOFError, OSError) as exc:
        raise PackageError("damaged") from exc
    except Exception as exc:
        if isinstance(exc, PackageError):
            raise
        raise PackageError("damaged") from exc
