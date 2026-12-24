"""The parts of a rehearsal that need the application. run.sh sends them into the api container.

It works on the fictional client "egov" and on the copy of the database that run.sh makes. The only
trace in the real local database is one invented person, who is erased.
"""

import base64
import contextlib
import hashlib
import io
import os
import sys
import uuid
import zipfile

ORG = "egov"


def new_secrets() -> dict[str, str]:
    from app import cli

    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        cli.main(["gen-secrets"])
    return dict(line.split("=", 1) for line in out.getvalue().split() if line.startswith("SCK_"))


def use(**values: str) -> None:
    """What a deployment with other secrets does to the settings."""
    from app.core.config import get_settings

    os.environ.update(values)
    get_settings.cache_clear()


def check(what: str, right: bool) -> None:
    print(f"  {'ok' if right else 'WRONG'}: {what}")
    if not right:
        raise SystemExit(1)


def person(name: str) -> None:
    from app.core.db import session_scope
    from app.services import users

    with session_scope(ORG) as db:
        new = users.NewUser(login_id=name, display_name="Rehearsal Person", roles=["worker"])
        user, _ = users.create(db, None, new, source="cli")
        print(user.id)


def erase(user_id: str) -> None:
    from app.core.db import session_scope, worker_engine
    from app.models import User
    from app.services import checkpoints
    from app.services.privacy import erasing

    with session_scope(ORG, worker_engine()) as db:
        user = db.get(User, uuid.UUID(user_id))
        assert user is not None and user.display_name == "Rehearsal Person"
        erasing.erase(db, user, by_ref="rehearsal", cause="rehearsal")
    with session_scope(ORG, worker_engine()) as db:  # a copy that is newer than the backup
        checkpoints.write(db)


def bucket(action: str) -> None:
    """A copy of the audit bucket for the copy of the database. The real one is not touched."""
    from app.adapters.storage import S3Storage, audit_storage

    source, target = S3Storage("swift-audit"), audit_storage()
    assert target.bucket != source.bucket
    if not target.ready():
        target.client.create_bucket(Bucket=target.bucket)
    for key in target.keys(""):
        target.delete(key)
    if action == "copy":
        for key in source.keys(""):
            target.put(key, b"".join(source.read(key)), "application/json")
    else:
        target.client.delete_bucket(Bucket=target.bucket)


def chain(expected: str) -> None:
    from app.core.db import session_scope, worker_engine
    from app.services import checkpoints

    with session_scope(ORG, worker_engine()) as db:
        found = checkpoints.verify(db)
    check(f"the audit chain is {expected}", found.ok == (expected == "whole"))


def named(user_id: str, expected: str) -> None:
    from app.core.db import session_scope, worker_engine
    from app.models import User

    with session_scope(ORG, worker_engine()) as db:
        user = db.get(User, uuid.UUID(user_id))
        found = "missing" if user is None else "erased" if not user.display_name else "present"
    check(f"the person erased after the backup is {expected}", found == expected)


def keys() -> None:
    """Every row of "Change a key" in docs/RUNBOOKS.md, on the copy."""
    from app import cli
    from app.adapters.storage import private_storage
    from app.core import security
    from app.core.db import session_scope, worker_engine
    from app.models import Package
    from app.repositories import delivery, sealed
    from app.services.knowledge import hosts, packages
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    from sqlalchemy import select

    tenants = cli._tenants(None)
    old = {name: os.environ[name] for name in new_secrets()}
    new = new_secrets()

    claims = security.AccessClaims(str(uuid.uuid4()), ORG, str(uuid.uuid4()))
    token, _ = security.issue_access(claims)
    use(SCK_JWT_SECRET=new["SCK_JWT_SECRET"], SCK_JWT_SECRET_PREVIOUS=old["SCK_JWT_SECRET"])
    check(
        "a session goes on while the secrets overlap", bool(security.read_access(token))
    )
    use(SCK_JWT_SECRET_PREVIOUS="")
    check("an old token stops when the overlap ends", security.read_access(token) is None)

    def opened() -> list[str]:
        found = []
        for tenant in tenants:
            with session_scope(tenant) as db:
                found += [security.unseal(getattr(r, column)) for r, column in sealed.every(db)]
        return sorted(found)  # an update changes the order of the rows

    before = opened()
    use(SCK_FERNET_KEY=f"{new['SCK_FERNET_KEY']},{old['SCK_FERNET_KEY']}")
    check("sealed values open with both keys", opened() == before)
    check("reseal runs", cli.main(["reseal"]) == 0)
    use(SCK_FERNET_KEY=new["SCK_FERNET_KEY"])
    after = opened()
    check(f"all {len(after)} sealed values open without the old key", after == before != [])

    digest = hosts._digest("sck_host_rehearsal")
    use(SCK_HOST_KEY_PEPPER=new["SCK_HOST_KEY_PEPPER"])
    check("old host keys stop with a new pepper", hosts._digest("sck_host_rehearsal") != digest)

    use(SCK_PACKAGE_SIGNING_PRIVATE_KEY=new["SCK_PACKAGE_SIGNING_PRIVATE_KEY"])
    checked = 0
    for tenant in tenants:
        with session_scope(tenant, worker_engine()) as db:
            for package in db.scalars(select(Package).where(Package.tenant_id == tenant)):
                key = delivery.signing_key(db, package.key_id)
                assert key is not None
                data = b"".join(private_storage().read(package.object_key))
                assert hashlib.sha256(data).hexdigest() == package.sha256
                with zipfile.ZipFile(io.BytesIO(data)) as z:
                    Ed25519PublicKey.from_public_bytes(base64.b64decode(key.public_key)).verify(
                        z.read("manifest.sig"), z.read("manifest.json")
                    )
                checked += 1
    check(f"{checked} packages keep a valid signature after the change", checked > 0)
    with session_scope(ORG) as db:
        _, key_id = packages._signer(db)
        published = {k.key_id for k in packages.keys(db)}
    check("the new public key is published beside the old one", key_id in published > {key_id})


if __name__ == "__main__":
    steps = {
        "person": person, "erase": erase, "bucket": bucket, "chain": chain, "named": named,
        "keys": keys,
    }  # fmt: skip
    steps[sys.argv[1]](*sys.argv[2:])
