import hashlib
import io
import json
import sqlite3
import zipfile
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi import Depends, FastAPI, Request
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, func, select
from sqlalchemy.orm import sessionmaker

from app import billing, dataops, phone
from app.auth import current_user, stepped_user
from app.core import digest, now, seal, uid
from app.db import Base, get_db
from app.models import Delivery, Identity, Message, Tombstone, User


@pytest.fixture
def station(tmp_path, monkeypatch):
    engine = create_engine("sqlite:///" + (tmp_path / "test.sqlite").as_posix())

    @event.listens_for(engine, "connect")
    def enable_constraints(connection, _):
        connection.execute("PRAGMA foreign_keys=ON")
        connection.isolation_level = None

    @event.listens_for(engine, "begin")
    def own_transaction(connection):
        connection.exec_driver_sql("BEGIN IMMEDIATE")

    sessions = sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(dataops, "SessionLocal", sessions)
    monkeypatch.setenv("UKRYTIE_DELETION_LEDGER", str(tmp_path / "ledger"))
    monkeypatch.delenv("ROBOKASSA_MODE", raising=False)
    Base.metadata.create_all(engine)
    ids = []
    with sessions.begin() as db:
        for label in ("one", "two"):
            owner_id = uid()
            ids.append(owner_id)
            address = label + "@private.test"
            db.add(User(id=owner_id, email=seal(address, f"user:{owner_id}:email"), email_digest=digest(address),
                        password_hash="disabled-for-test", verified_at=now()))
            db.flush()
            identity = Identity(user_id=owner_id, label=label, address=label + "@alias.test")
            db.add(identity)
            db.flush()
            mid = uid()
            fields = {"sender": label + "@shop.test", "body_text": label + "-secret", "subject": label}
            sealed = {key: seal(value, f"message:{mid}:{key}") for key, value in fields.items()}
            db.add(Message(id=mid, identity_id=identity.id, user_id=owner_id, conversation_id=uid(),
                           expires_at=now() + 3600, **sealed))

    def database():
        with sessions() as db:
            yield db

    def as_owner(request: Request, db=Depends(get_db)):
        return db.get(User, request.headers.get("X-Test-Owner", ids[0]))

    app = FastAPI()
    for router in (billing.router, dataops.router, phone.router):
        app.include_router(router, prefix="/api/v1")
    app.dependency_overrides.update({get_db: database, current_user: as_owner, stepped_user: as_owner})
    with TestClient(app, base_url="http://testserver/api/v1/") as client:
        yield client, sessions, ids
    engine.dispose()


def enable_test_store(monkeypatch):
    for key, value in {"MODE": "test", "MERCHANT": "shop", "TEST_PASSWORD1": "pw-one",
                       "TEST_PASSWORD2": "pw-two"}.items():
        monkeypatch.setenv("ROBOKASSA_" + key, value)


def new_order(client, key="order-1", **changes):
    return client.post("checkout", headers={"Idempotency-Key": key}, json={
        "plan_version_id": "plus-v1", "renewal_mode": "manual", "consent_version": "manual-v1", **changes})


def notification(result, amount="299.000000", **changes):
    fields = {"InvId": str(result["invoice"]), "OutSum": amount, "Shp_currency": "RUB",
              "Shp_mode": "test", "Shp_order": result["id"], **changes}
    extra = [key + "=" + fields[key] for key in sorted(fields) if key.startswith("Shp_")]
    data = [fields["OutSum"], fields["InvId"], "pw-two", *extra]
    fields["SignatureValue"] = hashlib.sha256(":".join(data).encode()).hexdigest().upper()
    return fields


def test_catalog_phone_and_closed_checkout(station):
    client, _, _ = station
    catalog = client.get("plans").json()
    assert catalog["payment_mode"] == "unavailable"
    assert [(p["aliases"], p["price_minor"]) for p in catalog["plans"]] == [(3, 0), (50, 29900)]
    assert client.get("phone/offers").json()["offers"] == []
    assert new_order(client).status_code == 503
    assert new_order(client, amount_minor=1).status_code == 422
    assert new_order(client, plan_version_id="phone").status_code == 422
    assert new_order(client, renewal_mode="recurring").status_code == 422


def test_signed_checkout_confirm_and_renew(station, monkeypatch, caplog):
    client, sessions, ids = station
    enable_test_store(monkeypatch)
    first = new_order(client).json()
    assert first["id"] == new_order(client).json()["id"] == new_order(client, "order-retry").json()["id"]
    query = parse_qs(urlsplit(first["checkout_url"]).query)
    parts = ["shop", "299.00", str(first["invoice"]), "pw-one", "Shp_currency=RUB", "Shp_mode=test",
             f"Shp_order={first['id']}"]
    assert query["IsTest"] == ["1"]
    assert query["SignatureValue"] == [hashlib.sha256(":".join(parts).encode()).hexdigest()]
    assert client.get("me/subscription").json()["plan_id"] == "free-v1"
    payload = notification(first)
    path = "webhooks/payments/robokassa/shop"
    for changed in ({"SignatureValue": "0"*64}, {"OutSum": "0.01"}, {"IsTest": "0"}):
        assert client.post(path, data={**payload, **changed}).status_code in {403, 409}
    for forged in (notification(first, "298.999999"), notification(first, Shp_currency="USD"),
                   notification(first, Shp_mode="live"), notification(first, Shp_order=uid())):
        assert client.post(path, data=forged).status_code == 409
    assert client.post("webhooks/payments/robokassa/another", data=payload).status_code == 404
    assert "code=INVALID_SIGNATURE" in caplog.text and payload["SignatureValue"] not in caplog.text
    assert client.get("me/subscription").json()["plan_id"] == "free-v1"
    # Independent connections may receive the same provider notification at once.
    def confirm():
        with sessions() as db:
            return billing.confirm_result(db, "shop", payload)
    with ThreadPoolExecutor(max_workers=3) as pool:
        assert list(pool.map(lambda _: confirm(), range(3))) == [f"OK{first['invoice']}"] * 3
    assert client.post(path, data=payload).text == f"OK{first['invoice']}"
    assert client.get("orders/" + first["id"], headers={"X-Test-Owner": ids[1]}).status_code == 404
    sub = client.get("me/subscription").json()
    assert sub["name"] == "Plus" and not sub["auto_renew"]
    assert client.get("me/entitlements").json()["plan"]["retention_days"] == 30
    second = new_order(client, "renewal").json()
    assert second["invoice"] != first["invoice"]
    assert client.post(path, data=notification(second)).status_code == 200
    end = client.get("me/subscription").json()["period_end"]
    assert end == sub["period_end"] + billing.PERIOD
    assert client.post("me/subscription/cancel").json()["period_end"] == end
    refund = "orders/" + first["id"] + "/refund-request"
    assert client.post(refund).json()["refund_status"] == "requested"
    assert client.post(refund).json()["requested_at"] == client.post(refund).json()["requested_at"]
    assert client.get("orders/" + first["id"]).json()["status"] == "paid"
    with sessions() as db:
        assert db.scalar(select(func.count()).select_from(billing.Grant)) == 2
        assert billing.quota_period(db, ids[0], at=end) == (end, end + billing.PERIOD)
        assert billing.current_plan(db, ids[0], at=end) == billing.FREE
    monkeypatch.delenv("ROBOKASSA_MODE")
    monkeypatch.delenv("ROBOKASSA_TEST_PASSWORD2")
    assert client.get("plans").json()["checkout_available"] is False
    with sessions() as db:
        assert billing.current_plan(db, ids[0]) == billing.PLUS
    monkeypatch.setenv("ROBOKASSA_MODE", "live")
    assert client.get("plans").json()["checkout_available"] is False
    assert client.get("me/subscription").json()["name"] == "Free"
    monkeypatch.setenv("ROBOKASSA_MODE", "test")
    monkeypatch.setenv("UKRYTIE_ENV", "production")
    assert client.get("plans").json()["checkout_available"] is False


def test_export_private_zip_and_one_time_token(station, monkeypatch):
    client, sessions, ids = station
    item = client.post("me/exports").json()
    path = f"me/exports/{item['id']}/download"
    token = {"X-Download-Token": item["download_token"]}
    assert client.get(path, headers={**token, "X-Test-Owner": ids[1]}).status_code == 404
    assert client.get(path, headers={"X-Download-Token": "unknown"}).status_code == 403
    response = client.get(path, headers=token)
    assert response.status_code == 200
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        assert archive.testzip() is None
        assert json.loads(archive.read("profile.ndjson"))["email"] == "one@private.test"
        assert json.loads(archive.read("messages.ndjson"))["body_text"] == "one-secret"
    assert client.get(path, headers=token).status_code == 403
    fresh = client.post("me/exports").json()
    assert fresh["id"] == item["id"] and fresh["download_token"] != item["download_token"]
    with sessions() as db:
        assert all("one-secret" not in v for v in db.scalars(select(dataops.ExportItem.content)))
    monkeypatch.setattr(dataops, "now", lambda: fresh["token_expires_at"])
    assert client.get(path, headers={"X-Download-Token": fresh["download_token"]}).status_code == 403
    monkeypatch.setattr(dataops, "now", lambda: fresh["expires_at"])
    dataops.sweep()
    assert client.get(path, headers=token).status_code == 404


def test_deletion_cancel_then_purge_and_replay(station, monkeypatch, tmp_path):
    client, sessions, ids = station
    with sessions() as db:
        engine = db.get_bind()
    backup_path = tmp_path / "old.sqlite"
    with sqlite3.connect(engine.url.database) as source, sqlite3.connect(backup_path) as backup:
        source.backup(backup)
    assert client.post("me/deletion", json={"confirmed": False}).status_code == 422
    assert client.post("me/deletion", json={"confirmed": True}).json()["status"] == "deletion_pending"
    with sessions.begin() as db:
        owner = db.get(User, ids[0])
        owner.status, owner.deletion_requested_at = "active", None
    assert dataops.replay_deletions() == 1
    with sessions() as db:
        assert db.get(User, ids[0]).status == "deletion_pending"
    assert client.delete("me/deletion").json()["status"] == "active"
    with sessions.begin() as db:
        db.get(User, ids[0]).status = "deletion_pending"
    assert dataops.replay_deletions() == 1
    with sessions() as db:
        assert db.get(User, ids[0]).status == "active"
    due = client.post("me/deletion", json={"confirmed": True}).json()["purge_after"]
    monkeypatch.setattr(dataops, "now", lambda: due)
    assert client.delete("me/deletion").status_code == 409
    dataops.sweep()
    dataops.sweep()
    # Restore a snapshot taken while the account and its content were still active.
    engine.dispose()
    with sqlite3.connect(backup_path) as backup, sqlite3.connect(engine.url.database) as restored:
        backup.backup(restored)
    with sessions() as db:
        assert db.get(User, ids[0]).status == "active"
        assert db.scalar(select(Message).where(Message.user_id == ids[0])) is not None
    assert dataops.replay_deletions() == 1
    with sessions() as db:
        assert db.get(User, ids[0]) is None
        assert db.get(User, ids[1]) is not None
        assert db.scalar(select(Message).where(Message.user_id == ids[0])) is None
        assert db.get(Tombstone, digest("one@alias.test")) is not None


def test_retention_removes_message_and_keeps_delivery_metadata(station, monkeypatch):
    _, sessions, ids = station
    at = now()
    with sessions.begin() as db:
        message = db.scalar(select(Message).where(Message.user_id == ids[0]))
        message.expires_at = at
        job = Delivery(user_id=ids[0], message_id=message.id, kind="forward", recipient="fixture",
                       subject="service payload", body_text="fixture", created_at=at - billing.DAY)
        db.add(job)
        db.flush()
        mid, did = message.id, job.id
    monkeypatch.setattr(dataops, "now", lambda: at)
    dataops.sweep()
    with sessions() as db:
        assert db.get(Message, mid) is None
        job = db.get(Delivery, did)
        assert job.state == "retention_expired" and job.message_id is None
        assert job.body_text is None and job.subject is None
    monkeypatch.setattr(dataops, "now", lambda: at + 30 * billing.DAY)
    dataops.sweep()
    with sessions() as db:
        assert db.get(Delivery, did) is None
