"""Operator commands (A-01 scripted install, seed and reset; retention).

    python -m app.manage reset [--no-activity] [--yes]   # drop data, recreate, reseed
    python -m app.manage seed                            # seed an empty database
    python -m app.manage purge-events                    # apply event retention
    python -m app.manage check                           # verify database and storage
    python -m app.manage add-user NAME --name "..." --roles sme   # named reviewers (D-12)

``reset`` refuses to run in production.
"""

from __future__ import annotations

import argparse
import shutil
import sys

from sqlalchemy import func, select, text

from app.core import db as db_module
from app.core.config import get_settings
from app.core.db import Base, session_scope
from app.models import User


def _confirm(args: argparse.Namespace, message: str) -> None:
    if args.yes:
        return
    if input(f"{message} Type 'yes' to continue: ").strip().lower() != "yes":
        print("Aborted.")
        sys.exit(1)


def reset(args: argparse.Namespace) -> None:
    settings = get_settings()
    if settings.environment == "production":
        print("Refusing to reset a production environment.", file=sys.stderr)
        sys.exit(2)
    _confirm(args, f"This deletes ALL data in {settings.database_url} and {settings.storage_dir}.")
    Base.metadata.drop_all(db_module.engine)
    Base.metadata.create_all(db_module.engine)
    shutil.rmtree(settings.storage_dir, ignore_errors=True)
    from app.seed_platform import seed

    with session_scope() as db:
        seed(db, with_activity=not args.no_activity)
    print("Reset complete: synthetic demonstration data seeded.")


def seed_cmd(_args: argparse.Namespace) -> None:
    from app.seed_platform import main

    main()


def purge_events(_args: argparse.Namespace) -> None:
    from app.services.analytics import purge_expired

    with session_scope() as db:
        tenants = db.scalars(select(User.tenant_id).distinct()).all()
        total = sum(purge_expired(db, tenant) for tenant in tenants)
    print(f"Purged {total} event(s) older than {get_settings().event_retention_days} days.")


def check(_args: argparse.Namespace) -> None:
    settings = get_settings()
    with session_scope() as db:
        db.execute(text("SELECT 1"))
        users = db.scalar(select(func.count()).select_from(User))
    settings.storage_dir.mkdir(parents=True, exist_ok=True)
    probe = settings.storage_dir / ".write-test"
    probe.write_text("ok")
    probe.unlink()
    from app.services.ocr import get_ocr_engine

    engine = get_ocr_engine()
    print(f"database: ok ({users} users)")
    print(f"storage:  ok ({settings.storage_dir})")
    print(f"ocr:      {engine.name} languages={sorted(engine.available_languages())}")
    print(f"extractor: {settings.extractor}  embedder: {settings.embedder}")


def add_user(args: argparse.Namespace) -> None:
    """Create a named user, e.g. the real SME, bilingual and hazard reviewers (D-12)."""
    import getpass

    from app.core.security import PlatformRole, hash_password

    roles = [r.strip() for r in args.roles.split(",") if r.strip()]
    unknown = [r for r in roles if r not in {p.value for p in PlatformRole}]
    if unknown or not roles:
        print(
            f"Unknown roles {unknown}; choose from {[p.value for p in PlatformRole]}",
            file=sys.stderr,
        )
        sys.exit(2)
    password = args.password or getpass.getpass("Password (min 12 characters): ")
    if len(password) < 12:
        print("Password must be at least 12 characters.", file=sys.stderr)
        sys.exit(2)
    with session_scope() as db:
        exists = db.scalar(
            select(User).where(
                User.tenant_id == args.tenant, User.username == args.username.lower()
            )
        )
        if exists:
            print("A user with that username already exists.", file=sys.stderr)
            sys.exit(2)
        db.add(
            User(
                tenant_id=args.tenant,
                username=args.username.lower(),
                display_name=args.name,
                password_hash=hash_password(password),
                roles=roles,
                work_role=args.work_role or None,
            )
        )
    print(f"Created {args.username} with roles {roles}.")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m app.manage")
    sub = parser.add_subparsers(dest="command", required=True)
    p_reset = sub.add_parser("reset", help="drop all data and reseed synthetic demo data")
    p_reset.add_argument("--no-activity", action="store_true", help="skip synthetic usage")
    p_reset.add_argument("--yes", action="store_true", help="do not ask for confirmation")
    p_reset.set_defaults(func=reset)
    sub.add_parser("seed", help="seed an empty database").set_defaults(func=seed_cmd)
    sub.add_parser("purge-events", help="apply event retention").set_defaults(func=purge_events)
    sub.add_parser("check", help="verify database, storage and OCR").set_defaults(func=check)
    p_user = sub.add_parser("add-user", help="create a named user")
    p_user.add_argument("username")
    p_user.add_argument("--name", required=True, help="display name")
    p_user.add_argument("--roles", required=True, help="comma-separated platform roles")
    p_user.add_argument("--work-role", default=None, help="operational role for workers")
    p_user.add_argument("--tenant", default="swift-demo")
    p_user.add_argument("--password", default=None, help="omit to be prompted")
    p_user.set_defaults(func=add_user)
    args = parser.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
