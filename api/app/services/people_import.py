"""Bulk people import from a CSV file."""

from __future__ import annotations

import csv
import io
import re
import secrets
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import ValidationFailed
from app.core.security import PlatformRole, hash_password
from app.models import LmsGroup, LmsGroupMember, User

MAX_ROWS = 300
CLIENT_ROLES = {
    r.value for r in (PlatformRole.CLIENT_ADMIN, PlatformRole.LEARNING_LEAD, PlatformRole.WORKER)
}
TEMPLATE = (
    "name,email,work_role,groups,role,username\n"
    "Asha Verma,asha.verma@example.invalid,cashier,Store 14;Night shift,worker,\n"
    "Ravi Nair,ravi.nair@example.invalid,supervisor,Store 14,learning_lead,\n"
)
_ALIASES = {
    "name": {"name", "full name", "display name", "display_name"},
    "email": {"email", "e-mail", "email address"},
    "work_role": {"work_role", "work role", "job", "job role", "role code", "position"},
    "groups": {"groups", "group", "team", "teams"},
    "role": {"role", "access", "access role"},
    "username": {"username", "user", "login", "user name"},
}
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class _Semicolon(csv.excel):
    delimiter = ";"


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9._-]+", ".", text.lower()).strip(".-_")[:60]


def parse(raw: bytes) -> list[dict[str, str]]:
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValidationFailed("Save the file as CSV (UTF-8) and try again") from exc
    sample = text[:2048]
    dialect: type[csv.Dialect] = _Semicolon if sample.count(";") > sample.count(",") else csv.excel
    reader = csv.reader(io.StringIO(text), dialect)
    rows = [r for r in reader if any(c.strip() for c in r)]
    if len(rows) < 2:
        raise ValidationFailed("The file needs a header row and at least one person")
    head = [h.strip().lower() for h in rows[0]]
    cols: dict[str, int] = {}
    for key, names in _ALIASES.items():
        for i, h in enumerate(head):
            if h in names:
                cols[key] = i
                break
    if "name" not in cols:
        raise ValidationFailed("The first row must include a “name” column")
    if len(rows) - 1 > MAX_ROWS:
        raise ValidationFailed(f"Import up to {MAX_ROWS} people at a time")
    out = []
    for r in rows[1:]:
        out.append({k: (r[i].strip() if i < len(r) else "") for k, i in cols.items()})
    return out


def plan(
    db: Session, tenant_id: str, rows: list[dict[str, str]], *, allowed_roles: set[str]
) -> list[dict[str, Any]]:
    """Decide what each row would do, without changing anything."""
    users = db.scalars(select(User).where(User.tenant_id == tenant_id)).all()
    by_name = {u.username: u for u in users}
    by_mail = {(u.email or "").lower(): u for u in users if u.email}
    seen_users: set[str] = set()
    seen_mail: set[str] = set()
    out = []
    for n, r in enumerate(rows, 2):  # row 1 is the header
        problems: list[str] = []
        name = r.get("name", "")
        email = r.get("email", "").lower()
        role = (r.get("role") or "worker").strip().lower().replace(" ", "_")
        if not name:
            problems.append("name is empty")
        if email and not _EMAIL.match(email):
            problems.append("email is not valid")
        if role not in allowed_roles:
            problems.append(f"role “{role}” is not one of {', '.join(sorted(allowed_roles))}")
        existing = by_mail.get(email) if email else None
        asked = _slug(r.get("username", ""))
        username = (
            existing.username
            if existing
            else (asked or _slug(email.split("@")[0] if email else name))
        )
        if existing is None and username in by_name:
            other = by_name[username]
            same_person = asked or not email or not other.email or other.email.lower() == email
            if same_person:
                existing = other
            else:  # a different person who happens to share a name: pick a free username
                base, i = username, 2
                while username in by_name or username in seen_users:
                    username = f"{base}{i}"
                    i += 1
        if len(username) < 3:
            problems.append("could not make a username; add a username or email")
        if username in seen_users:
            problems.append("appears twice in the file")
        if email and email in seen_mail:
            problems.append("email appears twice in the file")
        if existing and existing.id and set(existing.roles or []) & {"admin"}:
            problems.append("is an administrator; change them in People")
        seen_users.add(username)
        if email:
            seen_mail.add(email)
        groups = [g.strip() for g in re.split(r"[;|]", r.get("groups", "")) if g.strip()]
        out.append(
            {
                "row": n,
                "name": name,
                "email": email,
                "username": username,
                "role": role,
                "work_role": r.get("work_role", ""),
                "groups": groups,
                "action": "error" if problems else ("update" if existing else "create"),
                "problems": problems,
                "user_id": existing.id if existing else None,
            }
        )
    return out


def apply(db: Session, tenant_id: str, rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Make the changes the plan describes. New people get a temporary password, shown once."""
    groups = {
        g.name.lower(): g
        for g in db.scalars(select(LmsGroup).where(LmsGroup.tenant_id == tenant_id))
    }
    created: list[dict[str, str]] = []
    updated = 0
    touched: list[User] = []
    for r in rows:
        if r["action"] == "error":
            continue
        if r["action"] == "create":
            temp = secrets.token_urlsafe(9)
            user = User(
                tenant_id=tenant_id,
                username=r["username"],
                display_name=r["name"],
                password_hash=hash_password(temp),
                roles=[r["role"]],
                work_role=r["work_role"] or None,
                email=r["email"] or None,
            )
            db.add(user)
            db.flush()
            created.append({"name": user.display_name, "username": user.username, "password": temp})
        else:
            user = db.get(User, r["user_id"])
            if user is None:
                continue
            user.display_name = r["name"] or user.display_name
            if r["email"]:
                user.email = r["email"]
            if r["work_role"]:
                user.work_role = r["work_role"]
            updated += 1
        touched.append(user)
        for gname in r["groups"]:
            g = groups.get(gname.lower())
            if g is None:
                g = LmsGroup(tenant_id=tenant_id, name=gname)
                db.add(g)
                db.flush()
                groups[gname.lower()] = g
            if not db.scalar(
                select(LmsGroupMember.id).where(
                    LmsGroupMember.group_id == g.id, LmsGroupMember.user_id == user.id
                )
            ):
                db.add(LmsGroupMember(tenant_id=tenant_id, group_id=g.id, user_id=user.id))
    db.flush()
    return {"created": created, "updated": updated, "users": touched}
