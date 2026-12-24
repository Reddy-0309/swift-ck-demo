"""The file a person gets when they ask what is kept about them: JSON, a page to read, uploads."""

from __future__ import annotations

import json
import tempfile
import zipfile
from dataclasses import dataclass
from html import escape
from pathlib import Path
from typing import Any

from app.adapters.storage import private_storage
from app.core.db import TenantSession
from app.models import User
from app.repositories import privacy as repo

Sections = dict[str, list[dict[str, Any]]]
PROFILE = (
    "display_name", "login_id", "email", "language", "roles", "status", "is_minor", "work_role",
    "department", "location", "hired_on", "created_at",
)  # fmt: skip


@dataclass
class Contents:
    sections: Sections
    #: Name in the archive, and where the bytes are.
    files: list[tuple[str, str]]


def collect(db: TenantSession, user: User) -> Contents:
    profile = {name: getattr(user, name) for name in PROFILE}
    files = [
        (f"files/{n}-{Path(f.filename.replace(chr(92), '/')).name}", f.object_key)
        for n, f in enumerate(repo.work_files(db, user.id), start=1)
        if f.object_key
    ]
    return Contents({"Profile": [profile], **repo.about(db, user)}, files)


def _text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, dict | list):
        return json.dumps(value, ensure_ascii=False, default=str)
    return str(value)


def page(sections: Sections) -> str:
    out = [
        '<!doctype html><html lang="en"><meta charset="utf-8"><title>Your data</title>'
        "<style>body{font:16px/1.6 sans-serif;margin:2rem}table{border-collapse:collapse}"
        "td,th{border:1px solid #888;padding:.3rem .5rem;text-align:start;vertical-align:top}"
        "</style><h1>Your data</h1>"
    ]
    for name, rows in sections.items():
        out.append(f"<h2>{escape(name)}</h2>")
        if not rows:
            out.append("<p>Nothing is kept.</p>")
            continue
        heads = "".join(f'<th scope="col">{escape(k.replace("_", " "))}</th>' for k in rows[0])
        out.append(f"<table><tr>{heads}</tr>")
        for row in rows:
            cells = "".join(f'<td dir="auto">{escape(_text(v))}</td>' for v in row.values())
            out.append(f"<tr>{cells}</tr>")
        out.append("</table>")
    return "".join([*out, "</html>"])


def store(contents: Contents, key: str) -> int:
    """Builds the archive on disk, since handed-in files can be large. Returns its size."""
    storage = private_storage()
    with tempfile.TemporaryDirectory() as folder:
        target = Path(folder) / "copy.zip"
        with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("your-data.html", page(contents.sections))
            z.writestr(
                "your-data.json",
                json.dumps(contents.sections, ensure_ascii=False, indent=2, default=str),
            )
            for name, source in contents.files:
                with z.open(name, "w", force_zip64=True) as out:
                    for chunk in storage.read(source):
                        out.write(chunk)
        storage.put_files([(key, target, "application/zip")])
        return target.stat().st_size
