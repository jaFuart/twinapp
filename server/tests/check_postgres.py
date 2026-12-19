"""Run inside the disposable ukrytie-platform-qa Compose project."""
import json
import os
import secrets
from concurrent.futures import ThreadPoolExecutor
from email import policy
from email.message import EmailMessage
from threading import Barrier

from fastapi import HTTPException
from sqlalchemy import func, select, text

from app.billing import lock_account
from app.core import PRODUCTION, digest, now, seal, uid
from app.db import SessionLocal, engine
from app.extension import CLIENT_ID, active_owner, extension_session, site_alias
from app.extension_credentials import Fill, RegisterCredential, SaveCredential, register_credential, save_credential, signature
from app.mail_service import accept_envelope, materialize
from app.models import ExtensionAccess, Identity, User
from app.password_import import ImportBatch, PreviewBatch, commit_import, preview
from app.registration_code import CodeRequest, lookup, start
from app.schema_version import HEAD
from app.routes import CreateIdentity, create_identity
from app.vault import IdentityVault, SetupKey, setup_key, vault_contents
from vault_client import KEY_ID, box, decrypt, encrypt


def check_password_migration():
    owner_id, ident = uid(), uid()
    email = f"migration-{owner_id}@local.test"
    entries = [{"value": "legacy-test", "set_at": now()}]
    with SessionLocal.begin() as db:
        db.add(User(id=owner_id, email=seal(email, f"user:{owner_id}:email"), email_digest=digest(email),
                    password_hash="disabled-qa-account", verified_at=now()))
        db.flush()
        db.add(Identity(id=ident, user_id=owner_id, label="Migration", state="disabled"))
        db.flush()
        legacy = json.dumps({"username": "test", "passwords": entries, "totp": None})
        db.add(IdentityVault(identity_id=ident, version=3, contents=seal(legacy, f"identity-vault:v1:{owner_id}:{ident}")))

    gate = Barrier(2)

    def migrate():
        body = SetupKey(key_id=KEY_ID, items=[{"id": ident, "version": 3, "box": encrypt(ident, 4, entries)}])
        with SessionLocal() as db:
            gate.wait(timeout=10)
            return setup_key(body, lock_account(db, owner_id), db)

    with ThreadPoolExecutor(2) as pool:
        requests = [pool.submit(migrate) for _ in range(2)]
        assert all(request.result(timeout=15) == {"key_id": KEY_ID} for request in requests)
    with SessionLocal() as db:
        row = db.get(IdentityVault, ident)
        data, _ = vault_contents(row, owner_id, ident)
        assert row.version == 4 and db.get(User, owner_id).vault_key_id == KEY_ID
        assert "passwords" not in data and decrypt(data["box"]) == entries
    print("OK: concurrent migration retries committed the client-encrypted history once.")


def check_extension_save():
    origin, owner_id = "https://shop.example:8443", uid()
    signup_origin = "https://signup.example"
    token = "ukext_" + secrets.token_urlsafe(32)
    with SessionLocal.begin() as db:
        email = f"save-{owner_id}@local.test"
        owner = User(id=owner_id, email=seal(email, f"user:{owner_id}:email"), email_digest=digest(email),
                     password_hash="disabled-qa-account", verified_at=now(), vault_key_id=KEY_ID)
        db.add(owner)
        db.flush()
        installation = ExtensionAccess(user_id=owner.id, expires_at=now() + 1800, client_id=CLIENT_ID,
                                       token_digest=digest("extension-token:" + token))
        db.add(installation)
        db.flush()
        expires = now() + 300
        grant = f"{expires}.{signature(owner, installation, origin, expires)}"
        signup_grant = f"{expires}.{signature(owner, installation, signup_origin, expires)}"

    def race(operation, schema, envelopes, **fields):
        gate = Barrier(2)

        def attempt(envelope):
            with SessionLocal() as db:
                body = schema(box=envelope, **fields)
                gate.wait(timeout=10)
                try:
                    return operation(body, extension_session(db, "Bearer " + token), db)
                except HTTPException as error:
                    return {"status": error.detail["code"]}

        with ThreadPoolExecutor(2) as pool:
            return list(pool.map(attempt, envelopes))

    login = {"origin": origin, "grant": grant, "login": "same-login"}
    first = box(uid(), 1, "first")
    created = race(save_credential, SaveCredential, [first, first], action="create", **login)
    assert sorted(result["status"] for result in created) == ["created", "unchanged"]
    assert created[0]["id"] == created[1]["id"] == first["id"]
    updates = [box(first["id"], 2, value, decrypt(first)) for value in ("second", "third")]
    changed = race(save_credential, SaveCredential, updates, action="update",
                   identity_id=created[0]["id"], version=1, **login)
    assert sorted(result["status"] for result in changed) == ["VERSION_CONFLICT", "updated"]
    with SessionLocal() as db:
        assert db.get(IdentityVault, created[0]["id"]).version == 2 and db.get(User, owner_id).aliases_issued == 1
    print("OK: parallel extension saves created one card and accepted only one competing password update.")

    signup = {"origin": signup_origin, "grant": signup_grant}
    candidates = [box(uid(), 1, value) for value in ("test-candidate-first", "test-candidate-second")]
    attempts = race(register_credential, RegisterCredential, candidates, **signup)
    assert sorted(result["status"] for result in attempts) == ["REGISTRATION_CHANGED", "created"]
    winner = next(i for i, result in enumerate(attempts) if result["status"] == "created")
    duplicate = race(register_credential, RegisterCredential, [candidates[winner]] * 2, **signup)
    assert all(r == {**attempts[winner], "status": "unchanged"} for r in duplicate)
    with SessionLocal() as db:
        card = db.get(Identity, attempts[winner]["id"])
        assert card.extension_site == card.login_origin == signup_origin
        assert db.get(IdentityVault, card.id).version == 1 and db.get(User, owner_id).aliases_issued == 2
    print("OK: competing generator requests stored one password in its alias card; two retries reused it.")
    check_registration_email(attempts[winner], signup, token)


def check_registration_email(card, signup, token):
    def enqueue(code):
        letter = EmailMessage()
        sender = "shop@signup.example"
        letter["From"], letter["To"], letter["Subject"] = sender, card["address"], "Verify your email"
        letter.set_content("Registration code: " + code)
        with SessionLocal() as db:
            return accept_envelope(db, [card["address"]], letter.as_bytes(policy=policy.SMTP), sender)

    def invoke(handler, body):
        with SessionLocal() as db:
            return handler(body, extension_session(db, "Bearer " + token), db)

    old = enqueue("123456")
    ticket = invoke(start, Fill(**signup, identity_id=card["id"]))["ticket"]
    request = CodeRequest(**signup, ticket=ticket)
    with SessionLocal() as db:
        assert materialize(db, old)
    assert invoke(lookup, request) == {"state": "waiting"}
    for code in ("000001", "000002"):
        spool = enqueue(code)
        assert invoke(lookup, request) == {"state": "waiting"}
        with SessionLocal() as db:
            assert materialize(db, spool)
        assert invoke(lookup, request) == {"state": "ready", "code": code}
    print("OK: fresh registration receipts were ordered by intake; only the newest code was returned after processing.")


def check_password_import():
    owner_id = uid()
    email = f"import-{owner_id}@local.test"
    with SessionLocal.begin() as db:
        db.add(User(id=owner_id, email=seal(email, f"user:{owner_id}:email"), email_digest=digest(email),
                    password_hash="disabled-qa-account", verified_at=now(), vault_key_id=KEY_ID))

    rows = [{"row": index, "origin": "https://shop.example", "username": login}
            for index, login in enumerate(("first", "second", "third", "later"), 2)]
    with SessionLocal() as db:
        plan = preview(PreviewBatch(rows=rows), db.get(User, owner_id), db)
        assert plan["remaining"] == 3 and [item["status"] for item in plan["items"]] == ["new"] * 4
        create_identity(CreateIdentity(label="Allocated after preview"), db.get(User, owner_id), db, None)

    def commit_rows(batch, gate=None):
        body = ImportBatch(rows=[dict(row, box=box(uid(), 1, "synthetic-site-secret")) for row in batch])
        with SessionLocal() as db:
            owner = db.get(User, owner_id)
            if gate:
                gate.wait(timeout=10)
            result = commit_import(body, owner, db)
            assert result["remaining"] == 0
            return [item["status"] for item in result["items"]]

    with ThreadPoolExecutor(2) as pool:
        gate = Barrier(2)
        attempts = [pool.submit(commit_rows, rows[:3], gate) for _ in range(2)]
        results = sorted(attempt.result(timeout=15) for attempt in attempts)
    assert results == [["created", "created", "quota"], ["duplicate_existing", "duplicate_existing", "quota"]], results
    assert commit_rows(rows[3:]) == ["quota"]
    with SessionLocal() as db:
        total = db.scalar(select(func.count()).select_from(Identity).where(Identity.user_id == owner_id))
        imported = db.scalar(select(func.count()).select_from(Identity).join(IdentityVault).where(Identity.user_id == owner_id))
        assert db.get(User, owner_id).aliases_issued == total == 3 and imported == 2
    print("OK: parallel imports created two vaults once; changed and exhausted quotas were rechecked on commit.")


def check_workspace():
    from app.private_vault import ImportPrivate, import_private, private_index
    from app.auth import Input
    from app.workspace import OrganizerPatch, Schedule, add_schedule, organize
    from app.models import Reminder

    owner_id = uid()
    email = f"workspace-{owner_id}@local.test"
    with SessionLocal.begin() as db:
        db.add(User(id=owner_id, email=seal(email, f"user:{owner_id}:email"), email_digest=digest(email),
                    password_hash="disabled-qa-account", verified_at=now(), vault_key_id=KEY_ID, private_vault=True))

    def race(action):
        gate = Barrier(2)

        def request(index):
            with SessionLocal() as db:
                owner = db.get(User, owner_id)
                gate.wait(timeout=10)
                try:
                    return action(index, owner, db)
                except HTTPException as error:
                    return error.status_code

        with ThreadPoolExecutor(2) as pool:
            return list(pool.map(request, [0, 1], timeout=20))

    with SessionLocal() as db:
        snap = private_index(Input(), lock_account(db, owner_id), db)["snapshot"]
    records = [ImportPrivate(snapshot=snap, rows=[dict(row=1, name="Test", origin="https://shop.example",
               box=box(uid(), 1, "test-password"), login_box=None)]) for _ in range(2)]

    def submit(index, owner, db):
        result = import_private(records[index], lock_account(db, owner.id), db)
        return 201 if result["items"][0]["status"] == "created" else 500

    assert sorted(race(submit)) == [201, 409]
    with SessionLocal() as db:
        ident = db.scalars(select(Identity.id).where(Identity.user_id == owner_id)).one()
        assert db.get(User, owner_id).aliases_issued == 1

    def change(index, owner, db):
        body = OrganizerPatch(version=0, category=["Работа", "Покупки"][index], star=True)
        return organize(ident, body, lock_account(db, owner.id), db)["organizer"]["version"]

    assert sorted(race(change)) == [1, 409]

    def retry(_, owner, db):
        body = Schedule(name="Calendar", identity_id=ident, amount_minor=5000, interval="month", first_date="2027-01-31")
        return add_schedule(body, lock_account(db, owner.id), db, "workspace-retry")["id"]

    results = race(retry)
    assert results[0] == results[1] and isinstance(results[0], str)
    with SessionLocal() as db:
        assert db.scalars(select(Reminder.id).where(Reminder.user_id == owner_id)).one() == results[0]
    print("OK: private import and folder races preserved the first write, concurrent schedule retries created one row.")


def main():
    if PRODUCTION or os.getenv("UKRYTIE_QA") != "isolated" or engine.dialect.name != "postgresql":
        raise SystemExit("Для проверки требуется отдельная тестовая PostgreSQL и UKRYTIE_QA=isolated")
    owner_id = uid()
    email = f"qa-{owner_id}@local.test"
    with SessionLocal.begin() as db:
        print("PostgreSQL", db.scalar(text("SHOW server_version")))
        revision = db.scalar(text("SELECT version_num FROM alembic_version"))
        assert revision == HEAD, revision
        print("Alembic:", revision)
        db.add(User(id=owner_id, email=seal(email, f"user:{owner_id}:email"), email_digest=digest(email),
                    password_hash="disabled-qa-account", verified_at=now()))

    def issue(label, key, gate=None):
        with SessionLocal() as db:
            owner = db.get(User, owner_id)
            if gate:
                gate.wait(timeout=10)
            try:
                identity = create_identity(CreateIdentity(label=label), owner, db, key)
                return 201, identity["id"]
            except HTTPException as error:
                return error.status_code, error.detail["code"]

    with ThreadPoolExecutor(2) as pool:
        gate = Barrier(2)
        same = [pool.submit(issue, "First", "first-key", gate) for _ in range(2)]
        results = [job.result(timeout=15) for job in same]
        assert results[0] == results[1] and results[0][0] == 201, results
        assert issue("Second", "second-key")[0] == 201
        gate = Barrier(2)
        different = [pool.submit(issue, label, key, gate) for label,key in [("Third","third-key"),("Fourth","fourth-key")]]
        results = sorted(job.result(timeout=15) for job in different)
        assert results[0][0] == 201 and results[1] == (409, "QUOTA_EXCEEDED"), results
    with SessionLocal() as db:
        issued = db.get(User, owner_id).aliases_issued
        total = db.scalar(select(func.count()).select_from(Identity).where(Identity.user_id == owner_id))
        assert issued == total == 3, (issued,total)
    print("OK: parallel retry kept one identity; final-slot race returned 201/409; lifetime and allocated count both equal 3.")
    extension_owner = uid()
    address = f"extension-{extension_owner}@local.test"
    with SessionLocal.begin() as db:
        db.add(User(id=extension_owner, email=seal(address, f"user:{extension_owner}:email"),
                    email_digest=digest(address), password_hash="disabled-qa-account", verified_at=now()))

    def create_for_site(gate):
        with SessionLocal.begin() as db:
            gate.wait(timeout=10)
            owner = active_owner(db, extension_owner)
            return site_alias(db, owner, "https://shop.example", True)

    with ThreadPoolExecutor(4) as pool:
        gate = Barrier(4)
        results = list(pool.map(create_for_site, [gate] * 4))
    assert len({r["address"] for r in results}) == 1 and results[0]["state"] == "active"
    with SessionLocal() as db:
        issued = db.get(User, extension_owner).aliases_issued
        total = db.scalar(select(func.count()).select_from(Identity).where(Identity.user_id == extension_owner))
        assert issued == total == 1
    print("OK: four concurrent extension creations for one origin returned one address and consumed one slot.")
    check_password_migration()
    check_password_import()
    check_extension_save()
    check_workspace()


if __name__ == "__main__":
    main()
