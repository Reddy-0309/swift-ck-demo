"""Operator commands: ``python -m app.cli <command>``. There is no HTTP route for any of them."""

from __future__ import annotations

import argparse
import asyncio
import base64
import re
import sys
from collections.abc import Callable

from sqlalchemy import text

from app.core.config import SWIFT_TENANT, ConfigError, get_settings
from app.core.db import session_scope, worker_engine
from app.core.errors import DomainError

Args = argparse.Namespace


def gen_secrets(_: Args) -> int:
    """New random values for the required secrets. Store them in your secret manager."""
    import secrets

    from cryptography.fernet import Fernet
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives.serialization import (
        Encoding,
        NoEncryption,
        PrivateFormat,
    )

    pem = Ed25519PrivateKey.generate().private_bytes(
        Encoding.PEM, PrivateFormat.PKCS8, NoEncryption()
    )
    print(f"SCK_JWT_SECRET={secrets.token_urlsafe(48)}")
    print(f"SCK_FERNET_KEY={Fernet.generate_key().decode()}")
    print(f"SCK_HOST_KEY_PEPPER={secrets.token_urlsafe(48)}")
    print(f"SCK_PACKAGE_SIGNING_PRIVATE_KEY={base64.b64encode(pem).decode()}")
    return 0


def check_config(_: Args) -> int:
    get_settings()
    print("Configuration is valid.")
    return 0


def openapi(_: Args) -> int:
    """The API description that the web client's types are generated from."""
    import json

    from app.main import describe

    print(json.dumps(describe(), indent=1, ensure_ascii=False, sort_keys=True))
    return 0


def create_tenant(args: Args) -> int:
    from app.services import orgs

    kind = "swift" if args.id == SWIFT_TENANT else "client"
    with session_scope(args.id) as db:
        orgs.create(
            db,
            None,
            org_id=args.id,
            name=args.name,
            region=args.region or get_settings().region,
            kind=kind,
        )
    print(f"Created organisation {args.id}.")
    return 0


def create_admin(args: Args) -> int:
    from app.core.capabilities import ADMIN_ROLE
    from app.services import orgs, users

    with session_scope(args.org) as db:
        role = ADMIN_ROLE[orgs.current(db).kind]
        new = users.NewUser(
            login_id=args.login, display_name=args.name, roles=[role], email=args.email
        )
        _, code = users.create(db, None, new, source="cli")
    if code:
        print(f"One-time code (shown once): {code}")
    else:
        print("The activation code was sent by mail.")
    return 0


def seed_demo(args: Args) -> int:
    if get_settings().is_production:
        print("Refused: demo data cannot be loaded in production.", file=sys.stderr)
        return 2
    from app.seed import demo

    result = demo.run(args.password)
    print(f"Added {result.created} demo people.")
    print(f"Added {result.guides} demo guides and drafts.")
    print(f"Added {result.courses} demo courses.")
    print(f"Added {result.projects} demo projects.")
    if not demo.finish(wait_seconds=90):
        print("Two demo courses are not ready. Start the worker, then run seed-demo again.")
    if result.password:
        print(f"Password for the new demo people: {result.password}")
    for login, secret in result.totp_secrets.items():
        print(f"Authenticator secret for swift/{login}: {secret}")
    return 0


def _tenants(only: str | None) -> list[str]:
    if only:
        return [only]
    with session_scope("", worker_engine()) as db:
        return [str(t) for t in db.scalars(text("SELECT core.tenant_ids()"))]


def audit_verify(args: Args) -> int:
    from app.services import trust

    bad = 0
    for tenant_id in _tenants(args.org):
        with session_scope(tenant_id, worker_engine()) as db:
            result = trust.verify(db)
        bad += not result.ok
        state = "ok" if result.ok else f"BROKEN: {result.problem}"
        print(f"{tenant_id}: {result.entries} entries, {state}")
    return 1 if bad else 0


def revoke_package_key(args: Args) -> int:
    """After a leak. Hosts refuse packages signed with this key once they read the key list."""
    from app.core.security import utcnow
    from app.repositories import delivery

    with session_scope("", worker_engine()) as db:
        key = delivery.signing_key(db, args.key_id)
        if key is None:
            print("There is no such key.", file=sys.stderr)
            return 1
        key.revoked_at = key.revoked_at or utcnow()
    print(f"Key {args.key_id} is revoked. Set a new SCK_PACKAGE_SIGNING_PRIVATE_KEY and restart.")
    return 0


def erase_again(args: Args) -> int:
    """After restoring a backup, before the system opens: people erased since then go again."""
    from app.services.privacy import erasing

    count = 0
    for tenant_id in _tenants(args.org):
        with session_scope(tenant_id, worker_engine()) as db:
            count += erasing.again(db)
    print(f"Erased {count} people again.")
    return 0


def audit_restored(args: Args) -> int:
    """After restoring a backup, before the worker starts: says openly which entries are gone."""
    from app.services import checkpoints

    for tenant_id in _tenants(args.org):
        with session_scope(tenant_id, worker_engine()) as db:
            if last := checkpoints.restored(db):
                print(f"{tenant_id}: the restore is recorded. Entries up to {last} were lost.")
    print("Done.")
    return 0


def reindex(args: Args) -> int:
    from app.services.knowledge import search

    count = 0
    for tenant_id in _tenants(args.org):
        with session_scope(tenant_id, worker_engine()) as db:
            count += search.index_missing(db)
    print(f"Indexed {count} texts.")
    return 0


def reseal(_: Args) -> int:
    """After adding a new first key to SCK_FERNET_KEY, move stored values onto it."""
    from app.core import security
    from app.core.db import app_engine
    from app.repositories import sealed

    count = 0
    for tenant_id in _tenants(None):
        with session_scope(tenant_id, app_engine()) as db:
            for row, column in sealed.every(db):
                setattr(row, column, security.reseal(getattr(row, column)))
                count += 1
    print(f"Resealed {count} values. The old key can be removed once queued mail has been sent.")
    return 0


def jobs(args: Args) -> int:
    from procrastinate import PsycopgConnector

    from app.jobs import tasks  # noqa: F401  registers the tasks
    from app.jobs.queue import app
    from app.worker import conninfo

    async def go() -> int:
        connector = PsycopgConnector(conninfo=conninfo())
        with app.replace_connector(connector) as running:
            async with running.open_async():
                failed = list(await running.job_manager.list_jobs_async(status="failed"))
                if args.action == "failed":
                    for job in failed:
                        print(f"{job.id}\t{job.task_name}\tattempts={job.attempts}")
                    print(f"{len(failed)} failed jobs.")
                    return 0
                chosen = [j for j in failed if args.all or str(j.id) == args.id]
                for job in chosen:
                    await running.job_manager.retry_job(job)
                print(f"Queued {len(chosen)} jobs again.")
                return 0 if chosen else 1

    return asyncio.run(go())


def _org(value: str) -> str:
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,62}", value):
        raise argparse.ArgumentTypeError("use lower-case letters, digits and hyphens")
    return value


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="app.cli")
    sub = p.add_subparsers(required=True)

    def add(name: str, run: Callable[[Args], int], help_: str) -> argparse.ArgumentParser:
        c = sub.add_parser(name, help=help_)
        c.set_defaults(run=run)
        return c

    add("gen-secrets", gen_secrets, "print new random secrets")
    add("check-config", check_config, "check the environment and exit")
    add("openapi", openapi, "print the API description")
    c = add("create-tenant", create_tenant, "create an organisation ('swift' for Swift itself)")
    c.add_argument("id", type=_org)
    c.add_argument("name")
    c.add_argument("--region")
    c = add("create-admin", create_admin, "invite an administrator")
    c.add_argument("org", type=_org)
    c.add_argument("login")
    c.add_argument("name")
    c.add_argument("--email")
    c = add("seed-demo", seed_demo, "load synthetic data (never in production)")
    c.add_argument("--password", help="for local use; random when left out")
    c = add("audit-verify", audit_verify, "recompute audit chains against their checkpoints")
    c.add_argument("--org", type=_org)
    c = add("erase-again", erase_again, "after a restore: erase people who were erased before")
    c.add_argument("--org", type=_org)
    c = add(
        "audit-restored", audit_restored, "after a restore: record which audit entries are lost"
    )
    c.add_argument("--org", type=_org)
    c = add("reindex", reindex, "add approved texts that the search index is missing")
    c.add_argument("--org", type=_org)
    c = add("revoke-package-key", revoke_package_key, "stop trusting a package signing key")
    c.add_argument("key_id")
    add("reseal", reseal, "re-encrypt stored secrets with the newest key")
    c = add("jobs", jobs, "list or retry failed background jobs")
    c.add_argument("action", choices=("failed", "retry"))
    c.add_argument("--id")
    c.add_argument("--all", action="store_true")
    return p


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    try:
        run: Callable[[Args], int] = args.run
        return run(args)
    except (ConfigError, DomainError) as exc:
        print(str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
