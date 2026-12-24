"""SCORM, xAPI and cmi5 packages: check the archive, unpack it and read the manifest."""

from __future__ import annotations

import hashlib
import re
import stat
import zipfile
from collections.abc import Iterator
from pathlib import Path, PurePosixPath
from typing import Any
from urllib.parse import unquote, urlsplit
from xml.etree.ElementTree import Element

from defusedxml import ElementTree

from app.parsing import ParseError

MB = 1024 * 1024
MAX_FILES, MAX_BYTES, MAX_RATIO = 10_000, 2048 * MB, 100
MAX_ITEMS = 500
MANIFESTS = ("imsmanifest.xml", "cmi5.xml", "tincan.xml")
ARCHIVES = {".zip", ".rar", ".7z", ".gz", ".tar", ".tgz", ".bz2", ".xz", ".jar"}
#: The type we serve each file with. Anything else downloads as plain bytes.
TYPES = {
    ".html": "text/html; charset=utf-8", ".htm": "text/html; charset=utf-8",
    ".xhtml": "application/xhtml+xml", ".js": "text/javascript", ".mjs": "text/javascript",
    ".css": "text/css", ".json": "application/json", ".xml": "application/xml",
    ".xsd": "application/xml", ".dtd": "application/xml-dtd", ".txt": "text/plain; charset=utf-8",
    ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif",
    ".webp": "image/webp", ".svg": "image/svg+xml", ".ico": "image/x-icon", ".bmp": "image/bmp",
    ".mp3": "audio/mpeg", ".wav": "audio/wav", ".m4a": "audio/mp4", ".ogg": "audio/ogg",
    ".mp4": "video/mp4", ".m4v": "video/mp4", ".webm": "video/webm", ".ogv": "video/ogg",
    ".vtt": "text/vtt; charset=utf-8", ".woff": "font/woff", ".woff2": "font/woff2",
    ".ttf": "font/ttf", ".otf": "font/otf", ".eot": "application/vnd.ms-fontobject",
    ".pdf": "application/pdf", ".wasm": "application/wasm",
}  # fmt: skip


def unpack(source: Path) -> dict[str, Any]:
    try:
        archive = zipfile.ZipFile(source)
    except (zipfile.BadZipFile, OSError):
        raise ParseError("not_a_zip") from None
    with archive:
        entries = _checked(archive)
        root = _root(entries)
        files = _extract(archive, {n.removeprefix(root): i for n, i in entries.items()})
    names = {f["path"] for f in files}
    for manifest in MANIFESTS:
        found = next((f for f in files if f["path"].lower() == manifest), None)
        if found:
            break
    else:
        raise ParseError("manifest_missing")
    if found["size"] > 10 * MB:
        raise ParseError("manifest_too_large")
    try:
        tree = ElementTree.fromstring(Path(found["name"]).read_bytes(), forbid_dtd=False)
    except Exception:  # defusedxml raises several kinds for the attacks it stops
        raise ParseError("manifest_unreadable") from None
    warnings: set[str] = set()
    read = {"imsmanifest.xml": _scorm, "cmi5.xml": _cmi5, "tincan.xml": _tincan}[manifest]
    standard, title, items = read(tree, warnings)
    if not items:
        raise ParseError("nothing_to_launch")
    if len(items) > MAX_ITEMS:
        raise ParseError("too_many_items")
    for item in items:
        item["path"], item["query"] = _target(item.pop("href"), names)
    return {
        "standard": standard,
        "title": title[:200],
        "items": items,
        "warnings": sorted(warnings),
        "files": files,
    }


# ---------------------------------------------------------------------------- the archive


def _checked(archive: zipfile.ZipFile) -> dict[str, zipfile.ZipInfo]:
    """Refuse before writing anything. Sizes in the directory are claims; extraction counts."""
    entries: dict[str, zipfile.ZipInfo] = {}
    seen: set[str] = set()
    infos = archive.infolist()
    if len(infos) > MAX_FILES * 2:
        raise ParseError("too_many_files")
    for info in infos:
        name = info.filename
        path = PurePosixPath(name)
        kind = stat.S_IFMT(info.external_attr >> 16)
        if (
            "\\" in name
            or "\x00" in info.orig_filename
            or path.is_absolute()
            or re.match(r"^[A-Za-z]:", name)
            or ".." in path.parts
            or any(ord(ch) < 32 for ch in name)
            or len(name) > 480
        ):
            raise ParseError("unsafe_path")
        if kind not in (0, stat.S_IFREG, stat.S_IFDIR):
            raise ParseError("unsafe_file")
        if info.is_dir():
            continue
        if info.flag_bits & 1:
            raise ParseError("encrypted")
        clean = str(path)
        # Two names that differ only in case are one file on some systems.
        if clean.casefold() in seen:
            raise ParseError("duplicate_name")
        seen.add(clean.casefold())
        if path.suffix.lower() in ARCHIVES:
            raise ParseError("nested_archive")
        entries[clean] = info
    if len(entries) > MAX_FILES:
        raise ParseError("too_many_files")
    if sum(i.file_size for i in entries.values()) > MAX_BYTES:
        raise ParseError("too_large")
    return entries


def _root(entries: dict[str, zipfile.ZipInfo]) -> str:
    """People often zip the folder instead of its contents. Accept one folder around it all."""
    if any(n.lower() in MANIFESTS for n in entries):
        return ""
    tops = {n.split("/", 1)[0] + "/" for n in entries if "/" in n}
    if len(tops) == 1 and all("/" in n for n in entries):
        return tops.pop()
    return ""


def _extract(archive: zipfile.ZipFile, entries: dict[str, zipfile.ZipInfo]) -> list[dict[str, Any]]:
    files, total = [], 0
    # Hashes show which licensed files a package contains.
    for number, (path, info) in enumerate(entries.items()):
        name, size, digest = f"file{number:05d}", 0, hashlib.sha256()
        try:
            with archive.open(info) as source, Path(name).open("wb") as target:
                while chunk := source.read(MB):
                    size += len(chunk)
                    total += len(chunk)
                    if total > MAX_BYTES:
                        raise ParseError("too_large")
                    if size > 10 * MB and size > info.compress_size * MAX_RATIO:
                        raise ParseError("too_compressed")
                    digest.update(chunk)
                    target.write(chunk)
        except (zipfile.BadZipFile, NotImplementedError, EOFError, RuntimeError):
            raise ParseError("damaged") from None
        kind = TYPES.get(PurePosixPath(path).suffix.lower(), "application/octet-stream")
        files.append(
            {
                "path": path, "name": name, "size": size, "type": kind,
                "sha256": digest.hexdigest(),
            }
        )  # fmt: skip
    packed = sum(i.compress_size for i in entries.values())
    if total > 10 * MB and total > packed * MAX_RATIO:
        raise ParseError("too_compressed")
    return files


def _target(href: str, names: set[str]) -> tuple[str, str]:
    parts = urlsplit(href.strip())
    if parts.scheme or parts.netloc:
        raise ParseError("content_elsewhere")
    path = str(PurePosixPath(unquote(parts.path)))
    if ".." in PurePosixPath(path).parts or path.startswith("/"):
        raise ParseError("unsafe_path")
    if path not in names:
        raise ParseError("launch_file_missing")
    query = f"?{parts.query}" if parts.query else ""
    return path, (query + (f"#{parts.fragment}" if parts.fragment else ""))[:1000]


# ---------------------------------------------------------------------------- manifests


def _local(tag: object) -> str:
    return str(tag).rsplit("}", 1)[-1].lower()


def _kids(node: Element | None, name: str) -> Iterator[Element]:
    if node is not None:
        yield from (k for k in node if _local(k.tag) == name)


def _kid(node: Element | None, name: str) -> Element | None:
    return next(_kids(node, name), None)


def _text(node: Element | None) -> str:
    return " ".join("".join(node.itertext()).split()) if node is not None else ""


def _attr(node: Element, name: str) -> str:
    """Tools write the same attribute with different namespaces and capitals."""
    return next((v for k, v in node.attrib.items() if _local(k) == name), "")


def _number(value: str) -> float | None:
    try:
        n = float(value)
    except ValueError:
        return None
    return n if -1e6 < n < 1e6 else None


type Read = tuple[str, str, list[dict[str, Any]]]


def _item(id_: str, title: str, href: str, **more: Any) -> dict[str, Any]:
    base = {"tracked": True, "mastery": None, "threshold": None, "move_on": None, "data": ""}
    return {"id": id_[:255], "title": (title or id_)[:300], "href": href} | base | more


def _scorm(root: Element, warnings: set[str]) -> Read:
    version = _text(_kid(_kid(root, "metadata"), "schemaversion"))
    spaces = " ".join(str(n.tag) + " ".join(n.attrib) for n in root.iter())
    newer = "2004" in version or "1.3" in version or "adlcp_v1p3" in spaces
    base = _attr(root, "base")
    holder = _kid(root, "resources")
    base += _attr(holder, "base") if holder is not None else ""
    resources = {
        r.get("identifier", ""): (
            base + _attr(r, "base") + (r.get("href") or ""),
            _attr(r, "scormtype").lower() != "asset",
        )
        for r in _kids(holder, "resource")
    }
    listed = _kid(root, "organizations")
    choices = list(_kids(listed, "organization"))
    wanted = listed.get("default") if listed is not None else None
    chosen = next((o for o in choices if o.get("identifier") == wanted), None)
    if chosen is None and choices:
        chosen = choices[0]
    if len(choices) > 1:
        warnings.add("other_organisations_ignored")
    if next(_kids(root, "manifest"), None) is not None:
        warnings.add("sub_manifest_ignored")
    items: list[dict[str, Any]] = []

    def walk(node: Element, depth: int = 0) -> None:
        if depth > 20:
            raise ParseError("too_many_items")
        rules = _kid(node, "sequencing")
        if rules is not None and any(
            _local(x.tag)
            in (
                "sequencingrules",
                "rolluprules",
                "limitconditions",
                "mapinfo",
                "randomizationcontrols",
            )
            or (_local(x.tag) == "controlmode" and (x.get("flow") or x.get("forwardOnly")))
            for x in rules.iter()
        ):
            warnings.add("sequencing_not_supported")
        if _kid(node, "prerequisites") is not None:
            warnings.add("prerequisites_not_supported")
        for item in _kids(node, "item"):
            href, tracked = resources.get(item.get("identifierref", ""), ("", False))
            if href and item.get("isvisible", "true") != "false":
                measure = next(
                    (_text(x) for x in item.iter() if _local(x.tag) == "minnormalizedmeasure"), ""
                )
                mastery = _number(measure) if newer else _number(_text(_kid(item, "masteryscore")))
                threshold = _kid(item, "completionthreshold")
                items.append(
                    _item(
                        item.get("identifier", "") or f"item-{len(items) + 1}",
                        _text(_kid(item, "title")),
                        href + (item.get("parameters") or ""),
                        tracked=tracked,
                        mastery=mastery,
                        threshold=_number(threshold.get("minProgressMeasure") or _text(threshold))
                        if threshold is not None
                        else None,
                        data=_text(_kid(item, "datafromlms"))[:4096],
                    )
                )
            walk(item, depth + 1)

    if chosen is not None:
        walk(chosen)
        name = _text(_kid(chosen, "title"))
    else:
        name = ""
        # A package without a table of contents: every launchable resource, in order.
        items += [_item(i, i, href, tracked=t) for i, (href, t) in resources.items() if href and t]
    if len({i["id"] for i in items}) != len(items):
        raise ParseError("manifest_unreadable")
    return ("scorm2004" if newer else "scorm12"), name, items


def _words(node: Element | None) -> str:
    """The first of several translations."""
    first = _kid(node, "langstring")
    return _text(first if first is not None else node)


def _cmi5(root: Element, warnings: set[str]) -> Read:
    items = [
        _item(
            au.get("id", ""),
            _words(_kid(au, "title")),
            _text(_kid(au, "url")),
            mastery=_number(au.get("masteryScore", "")),
            move_on=au.get("moveOn", "NotApplicable"),
            data=_text(_kid(au, "launchparameters"))[:4096],
        )
        for au in root.iter()
        if _local(au.tag) == "au" and au.get("id")
    ]
    return "cmi5", _words(_kid(_kid(root, "course"), "title")), items


def _tincan(root: Element, warnings: set[str]) -> Read:
    items = [
        _item(a.get("id", ""), _text(_kid(a, "name")), _text(_kid(a, "launch")))
        for a in root.iter()
        if _local(a.tag) == "activity" and a.get("id") and _kid(a, "launch") is not None
    ]
    return "xapi", items[0]["title"] if items else "", items
