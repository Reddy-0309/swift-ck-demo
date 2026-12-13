"""Hosting e-learning packages: detect the standard, find the launch file, serve files safely.

A package is stored as the original zip. Files are read out of it on request, so nothing is
unpacked onto a disk and the same code works on a database-backed, stateless host.
"""

from __future__ import annotations

import io
import mimetypes
import posixpath
import zipfile
from functools import lru_cache
from typing import Any

from defusedxml import ElementTree as ET
from defusedxml.common import DefusedXmlException
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import NotFound, ValidationFailed
from app.models import LmsPackage
from app.services import storage

MAX_FILES = 4000
MAX_UNPACKED = 250 * 1024 * 1024
STANDARDS = {"scorm12", "scorm2004", "xapi", "cmi5"}


def _strip(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _children(node: Any, name: str) -> list[Any]:
    return [c for c in node if _strip(c.tag) == name]


def _text(node: Any, name: str) -> str:
    for c in node.iter():
        if _strip(c.tag) == name and (c.text or "").strip():
            return c.text.strip()
    return ""


def _safe_name(name: str) -> str | None:
    if name.endswith("/") or "\\" in name:
        return None
    norm = posixpath.normpath(name)
    if norm.startswith(("/", "..")) or "/../" in f"/{norm}/":
        raise ValidationFailed("The package contains an unsafe file path")
    return norm


def _open_zip(data: bytes) -> zipfile.ZipFile:
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise ValidationFailed("That file is not a valid .zip package") from exc
    infos = zf.infolist()
    if len(infos) > MAX_FILES or sum(i.file_size for i in infos) > MAX_UNPACKED:
        raise ValidationFailed("The package is too large to host")
    for info in infos:
        _safe_name(info.filename)
    return zf


def _read(zf: zipfile.ZipFile, name: str) -> bytes | None:
    for info in zf.infolist():
        if posixpath.normpath(info.filename) == name:
            return zf.read(info)
    return None


def _parse_scorm(raw: bytes) -> dict[str, Any]:
    try:
        root = ET.fromstring(raw)
    except (ET.ParseError, DefusedXmlException) as exc:
        raise ValidationFailed("imsmanifest.xml could not be read") from exc
    version = _text(root, "schemaversion")
    standard = "scorm12" if version.startswith("1.2") or not version else "scorm2004"
    title = ""
    orgs = next((c for c in root if _strip(c.tag) == "organizations"), None)
    resources = {
        r.get("identifier"): r
        for res in _children(root, "resources")
        for r in _children(res, "resource")
    }
    ref = None
    if orgs is not None:
        wanted = orgs.get("default")
        chosen = next(
            (o for o in _children(orgs, "organization") if o.get("identifier") == wanted),
            next(iter(_children(orgs, "organization")), None),
        )
        if chosen is not None:
            title = _text(chosen, "title")
            for item in chosen.iter():
                if _strip(item.tag) == "item" and item.get("identifierref"):
                    ref = resources.get(item.get("identifierref"))
                    break
    if ref is None and resources:
        ref = next(iter(resources.values()))
    href = (ref.get("href") if ref is not None else "") or ""
    if not href:
        raise ValidationFailed("The SCORM manifest has no launchable resource")
    params = ""
    if ref is not None:
        for item in root.iter():
            if _strip(item.tag) == "item" and item.get("identifierref") == ref.get("identifier"):
                params = item.get("parameters") or ""
                break
    return {
        "standard": standard,
        "title": title,
        "launch": href + params,
        "scos": _scos(orgs, resources),
    }


def _scos(orgs: Any, resources: dict[str, Any]) -> list[dict[str, str]]:
    """Every launchable unit in the default organisation, in course order."""
    if orgs is None:
        return []
    wanted = orgs.get("default")
    chosen = next(
        (o for o in _children(orgs, "organization") if o.get("identifier") == wanted),
        next(iter(_children(orgs, "organization")), None),
    )
    if chosen is None:
        return []
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    for item in chosen.iter():
        if _strip(item.tag) != "item" or not item.get("identifierref"):
            continue
        res = resources.get(item.get("identifierref"))
        if res is None or not res.get("href"):
            continue
        kind = (res.get("scormType") or res.get("scormtype") or "").lower()
        for key, val in res.attrib.items():
            if _strip(key).lower() == "scormtype":
                kind = val.lower()
        if kind == "asset":
            continue
        href = res.get("href", "") + (item.get("parameters") or "")
        if href in seen:
            continue
        seen.add(href)
        out.append(
            {
                "id": item.get("identifier") or item.get("identifierref") or "",
                "title": _text(item, "title") or res.get("identifier", ""),
                "launch": href,
            }
        )
    return out


def _parse_xapi(raw: bytes) -> dict[str, Any]:
    try:
        root = ET.fromstring(raw)
    except (ET.ParseError, DefusedXmlException) as exc:
        raise ValidationFailed("tincan.xml could not be read") from exc
    activity = next((a for a in root.iter() if _strip(a.tag) == "activity"), None)
    launch = _text(activity, "launch") if activity is not None else ""
    if not launch:
        raise ValidationFailed("The xAPI package has no launch file")
    return {
        "standard": "xapi",
        "title": _text(activity, "name"),
        "launch": launch,
        "activity_id": activity.get("id", ""),
    }


def _parse_cmi5(raw: bytes) -> dict[str, Any]:
    try:
        root = ET.fromstring(raw)
    except (ET.ParseError, DefusedXmlException) as exc:
        raise ValidationFailed("cmi5.xml could not be read") from exc
    au = next((a for a in root.iter() if _strip(a.tag) == "au"), None)
    launch = _text(au, "url") if au is not None else ""
    if not launch:
        raise ValidationFailed("The cmi5 package has no assignable unit to launch")
    return {
        "standard": "cmi5",
        "title": _text(root, "langstring"),
        "launch": launch,
        "activity_id": au.get("id", ""),
    }


def inspect_package(data: bytes) -> dict[str, Any]:
    """Return ``standard``, ``title``, ``launch`` (relative to the zip root) and file count."""
    zf = _open_zip(data)
    names = {posixpath.normpath(i.filename) for i in zf.infolist() if not i.is_dir()}
    if "imsmanifest.xml" in names:
        info = _parse_scorm(_read(zf, "imsmanifest.xml") or b"")
    elif "cmi5.xml" in names:
        info = _parse_cmi5(_read(zf, "cmi5.xml") or b"")
    elif "tincan.xml" in names:
        info = _parse_xapi(_read(zf, "tincan.xml") or b"")
    else:
        raise ValidationFailed(
            "No imsmanifest.xml, tincan.xml or cmi5.xml at the top of the zip. "
            "Zip the package contents, not the folder that holds them."
        )
    launch_file = info["launch"].split("?", 1)[0].split("#", 1)[0]
    if posixpath.normpath(launch_file) not in names:
        raise ValidationFailed(f"The launch file '{launch_file}' is missing from the package")
    info["files"] = len(names)
    info["scos"] = [
        sco
        for sco in info.get("scos", [])
        if posixpath.normpath(sco["launch"].split("?", 1)[0].split("#", 1)[0]) in names
    ]
    return info


def store_package(
    db: Session, *, tenant_id: str, data: bytes, filename: str, user_id: str | None
) -> LmsPackage:
    if len(data) > get_settings().max_upload_bytes:
        raise ValidationFailed("The package is larger than the upload limit")
    info = inspect_package(data)
    path, digest = storage.save_bytes(tenant_id, "lms", data, ".zip")
    pkg = LmsPackage(
        tenant_id=tenant_id,
        standard=info["standard"],
        title=(info["title"] or filename.rsplit(".", 1)[0])[:300],
        launch_path=info["launch"],
        blob_path=path,
        sha256=digest,
        size_bytes=len(data),
        file_count=info["files"],
        manifest={k: v for k, v in info.items() if k not in {"files"}},
        uploaded_by=user_id,
    )
    db.add(pkg)
    db.flush()
    return pkg


@lru_cache(maxsize=6)
def _zip_for(blob_path: str) -> tuple[zipfile.ZipFile, dict[str, zipfile.ZipInfo]]:
    zf = zipfile.ZipFile(io.BytesIO(storage.read_bytes(blob_path)))
    index = {posixpath.normpath(i.filename): i for i in zf.infolist() if not i.is_dir()}
    return zf, index


def read_file(pkg: LmsPackage, relative: str) -> tuple[bytes, str]:
    """One file out of the package, with its media type."""
    name = posixpath.normpath(relative.lstrip("/"))
    if name.startswith("..") or not name or name == ".":
        raise NotFound("File not found in the package")
    zf, index = _zip_for(pkg.blob_path)
    info = index.get(name)
    if info is None:
        raise NotFound("File not found in the package")
    kind = mimetypes.guess_type(name)[0] or "application/octet-stream"
    if name.endswith((".js", ".mjs")):
        kind = "text/javascript"
    return zf.read(info), kind
