"""Guest, dashboard and restricted Android parking actions on isolated accounts."""
import secrets
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, delete, inspect, select
from sqlalchemy.orm import Session

from app import dataops, db as database, parking
from app.auth import SESSION_IDLE_TTL
from app.core import PUBLIC_URL, digest, now, seal, uid
from app.main import app
from app.models import Device, ParkingCard, ParkingGrant, ParkingSignal, User
from test_platform import API, account, station
from test_mobile_notifications import bearer, enable, sign_in

BASE = API + "/parking"
PHONE = BASE + "/notifications"
PUBLIC = BASE + "/guest"


def guest():
    return TestClient(app, base_url=PUBLIC_URL, headers={"Origin": PUBLIC_URL})


def create(owner):
    r = owner.post(BASE + "/card", json={})
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    return r.json()["card"]


def ticket(card):
    return {"code": card["url"].split("#")[1], "guest": secrets.token_urlsafe(32)}


def send(visitor, session, reason="blocked"):
    return visitor.post(PUBLIC + "/send", json={**session, "reason": reason})


def subscribe(owner, previous=None):
    r = owner.post(PHONE + "/subscribe", json={"previous_token": previous})
    r.raise_for_status()
    token = r.json()["token"]
    return bearer(token), token


@pytest.mark.parametrize(("reason", "answer"), [("blocked", 0), ("lights", 1), ("window", 0)])
def test_guest_to_notification_roundtrip_and_close(station, reason, answer):
    owner = account(station, "car@local.test")
    visitor = guest()
    assert owner.get(BASE + "/card").json() == {"card": None}
    card = create(owner)
    assert card["url"].startswith(PUBLIC_URL + "/park#")
    assert create(owner) == card == owner.get(BASE + "/card").json()["card"]
    assert card["version"] == 1 and card["live"]
    qr = card["qr"]
    assert 33 <= len(qr) < 80 and all(len(r) == len(qr) and set(r) <= set("01") for r in qr)
    assert all("1" not in r for r in qr[:4] + qr[-4:])
    assert all(r.startswith("0000") and r.endswith("0000") for r in qr)
    body = ticket(card)
    phone, token = subscribe(owner)
    assert visitor.post(PUBLIC + "/check", json={"code": body["code"]}).json() == {"live": True}
    delivered = send(visitor, body, reason)
    assert delivered.status_code == 200 and delivered.headers["referrer-policy"] == "no-referrer"
    assert delivered.json()["state"] == "sent" and 0 < delivered.json()["remaining"] <= parking.DIALOG_TTL
    assert set(delivered.json()) == {"state", "reason", "remaining", "answer"}
    assert send(visitor, body, reason).json()["state"] == "sent"
    events = phone.get(PHONE + "/events").json()["signals"]
    assert len(events) == 1 and events[0]["reason"] == reason
    signal = events[0]["id"]
    assert set(events[0]) == {"id", "reason", "answer", "created_at", "remaining"}
    assert owner.get(BASE + "/signals").json()["signals"][0]["id"] == signal
    with station() as db:
        assert body["code"] not in db.scalar(select(ParkingCard)).code
        assert body["guest"] != db.scalar(select(ParkingSignal)).guest_digest
        assert token != db.scalar(select(ParkingGrant)).token_digest
    url = PHONE + "/" + signal + "/reply"
    assert phone.post(url, json={"answer": answer}).json() == {"ok": True}
    assert phone.post(url, json={"answer": answer}).status_code == 200
    assert phone.post(url, json={"answer": 1-answer}).status_code == 409
    assert phone.get(PHONE + "/events").json()["signals"] == []
    status = visitor.post(PUBLIC + "/status", json=body).json()
    assert status["state"] == "answered" and status["answer"] == answer and status["reason"] == reason
    assert visitor.post(PUBLIC + "/close", json=body).json() == {"state": "closed"}
    assert send(visitor, body, reason).json() == {"state": "closed"}
    assert phone.post(url, json={"answer": answer}).status_code == 404
    assert owner.get(BASE + "/signals").json()["signals"] == []


def test_two_guests_and_unrelated_owners_cannot_read_or_change_each_other(station):
    owner, other = (account(station, name+"@local.test") for name in ("own", "other"))
    visitor = guest()
    first, second = create(owner), create(other)
    a, b = ticket(first), ticket(first)
    send(visitor, a).raise_for_status()
    send(visitor, b, "lights").raise_for_status()
    rows = owner.get(BASE + "/signals").json()["signals"]
    assert len(rows) == 2
    signal = next(i["id"] for i in rows if i["reason"] == "blocked")
    path = BASE + "/signals/" + signal
    assert other.get(BASE + "/signals").json()["signals"] == []
    assert other.post(path + "/close", json={}).status_code == 404
    assert other.post(path + "/reply", json={"answer": 0}).status_code == 404
    intruder, _ = subscribe(other)
    assert intruder.post(PHONE + "/" + signal + "/reply", json={"answer": 1}).status_code == 404
    assert owner.post(path + "/reply", json={"answer": 1}).status_code == 200
    for bad in (ticket(first), {**a, "code": ticket(second)["code"]}):
        assert visitor.post(PUBLIC + "/status", json=bad).json() == {"state": "closed"}
        assert visitor.post(PUBLIC + "/close", json=bad).json() == {"state": "closed"}
    assert visitor.post(PUBLIC + "/status", json=a).json()["answer"] == 1
    assert visitor.post(PUBLIC + "/status", json=b).json()["state"] == "sent"
    assert owner.post(path + "/close", json={}).status_code == 200
    assert visitor.post(PUBLIC + "/status", json=a).json() == {"state": "closed"}
    assert visitor.post(PUBLIC + "/status", json=b).json()["state"] == "sent"


def test_pause_resume_reissue_and_stale_clients(station):
    owner, visitor = account(station, "switch@local.test"), guest()
    card = create(owner)
    body = ticket(card)
    send(visitor, body).raise_for_status()
    switch = BASE + "/card/switch"
    off = owner.post(switch, json={"version": 1, "live": False}).json()["card"]
    assert not off["live"] and off["version"] == 2
    assert owner.get(BASE + "/signals").json() == {"signals": [], "live": False, "version": 2}
    assert owner.post(switch, json={"version": 2, "live": False}).json()["card"] == off
    assert visitor.post(PUBLIC + "/check", json={"code": body["code"]}).json() == {"live": False}
    assert send(visitor, ticket(card)).status_code == 404
    assert visitor.post(PUBLIC + "/status", json=body).json() == {"state": "closed"}
    assert owner.post(switch, json={"version": 1, "live": True}).status_code == 409
    assert owner.post(BASE + "/card/rotate", json={"version": 1}).status_code == 409
    on = owner.post(switch, json={"version": 2, "live": True}).json()["card"]
    assert on["live"] and on["url"] == card["url"]
    assert owner.get(BASE + "/signals").json()["signals"] == []
    send(visitor, ticket(card)).raise_for_status()
    new = owner.post(BASE + "/card/rotate", json={"version": 3}).json()["card"]
    assert new["url"] != card["url"] and new["qr"] != card["qr"]
    assert send(visitor, ticket(card)).status_code == 404
    assert owner.get(BASE + "/signals").json()["signals"] == []
    assert send(visitor, ticket(new)).status_code == 200


def test_anti_spam_concurrency_and_lost_response(station):
    owner, visitor = account(station, "limits@local.test"), guest()
    with ThreadPoolExecutor(3) as pool:
        cards = list(pool.map(lambda _: create(owner), range(3)))
    assert cards[0] == cards[1] == cards[2]
    card = cards[0]
    body = ticket(card)
    with ThreadPoolExecutor(3) as pool:
        assert all(x.status_code == 200 for x in pool.map(lambda _: send(visitor, body), range(3)))
    assert send(visitor, body, "window").status_code == 409
    rows = owner.get(BASE + "/signals").json()["signals"]
    assert len(rows) == 1
    path = BASE + "/signals/" + rows[0]["id"] + "/reply"
    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(lambda i: owner.post(path, json={"answer": i}).status_code, [0, 1])) == [200, 409]
    for _ in range(2):
        other = ticket(card)
        send(visitor, other).raise_for_status()
        visitor.post(PUBLIC + "/close", json=other).raise_for_status()
    assert send(visitor, ticket(card)).status_code == 429


def test_owner_csrf_origin_preset_validation_and_device_scopes(station):
    owner, visitor = account(station, "secure@local.test"), guest()
    assert visitor.get(BASE + "/card").status_code == 401
    assert owner.post(BASE + "/card", json={}, headers={"X-CSRF-Token": ""}).status_code == 403
    assert owner.post(PHONE + "/subscribe", json={}).status_code == 409
    card = create(owner)
    body = ticket(card)
    assert visitor.post(PUBLIC + "/send", json={**body, "reason": "lights"},
                        headers={"Origin": "https://foreign.test"}).status_code == 403
    assert send(visitor, body, "arbitrary").status_code == 422
    assert send(visitor, {**body, "phone": "+0000"}).status_code == 422
    assert send(visitor, {**body, "guest": "wrong"}).status_code == 422
    assert send(visitor, {**body, "code": "wrong"}).status_code == 422
    assert visitor.get(PUBLIC + "/send").status_code == 405
    send(visitor, body).raise_for_status()
    phone, _ = subscribe(owner)
    mail, cursor = enable(owner)
    assert mail.get(PHONE + "/events").status_code == 401
    assert phone.get(API + "/mobile/notifications/events?cursor=" + cursor).status_code == 401
    for endpoint in (BASE + "/card", BASE + "/signals", API + "/me", API + "/messages", API + "/identities"):
        assert phone.get(endpoint).status_code == 401
    assert phone.post(BASE + "/card/rotate", json={"version": 1}).status_code == 401
    assert owner.get(PHONE + "/events").status_code == 401
    sid = phone.get(PHONE + "/events").json()["signals"][0]["id"]
    for bad in ("wrong", "b"*150, sid + "0", "a%00b"):
        assert phone.post(PHONE + "/" + bad + "/reply", json={"answer": 0}).status_code == 422
        assert owner.post(BASE + "/signals/" + bad + "/close", json={}).status_code == 422
        assert owner.post(BASE + "/signals/" + bad + "/reply", json={"answer": 1}).status_code == 422
    for value in (None, True, 2, -1, "0", "Выходите"):
        assert phone.post(PHONE + "/" + sid + "/reply", json={"answer": value}).status_code == 422
    assert phone.post(PHONE + "/unsubscribe", json={}).status_code == 200
    assert phone.get(PHONE + "/events").status_code == 401
    assert mail.get(API + "/mobile/notifications/events?cursor=" + cursor).status_code == 200


def test_relogin_revocation_and_session_expiry(station):
    email = "grant@local.test"
    owner = account(station, email)
    create(owner)
    original, _ = subscribe(owner)
    restored, old = subscribe(owner)
    assert original.get(PHONE + "/events").status_code == 401
    mobile = sign_in(email)
    replacement, token = subscribe(mobile, old)
    assert restored.get(PHONE + "/events").status_code == 401
    assert replacement.get(PHONE + "/events").status_code == 200
    current, _ = subscribe(mobile, token)
    assert replacement.post(PHONE + "/unsubscribe", json={}).status_code == 401
    assert current.get(PHONE + "/events").status_code == 200
    mobile.post(API + "/auth/logout", json={}).raise_for_status()
    assert current.get(PHONE + "/events").status_code == 401
    fresh, _ = subscribe(owner)
    with station.begin() as db:
        db.scalar(select(Device)).last_seen_at = now() - SESSION_IDLE_TTL
    assert fresh.get(PHONE + "/events").status_code == 401


def test_pause_between_scanning_and_locking_the_card(station, monkeypatch):
    owner, visitor = account(station, "paused@local.test"), guest()
    card = create(owner)
    body = ticket(card)
    lock = parking.lock_account

    def pause_before_lock(db, owner_id):
        # Release SQLite's single-writer lock so a second request can finish first.
        db.commit()
        owner.post(BASE + "/card/switch", json={"version": card["version"], "live": False}).raise_for_status()
        return lock(db, owner_id)

    monkeypatch.setattr(parking, "lock_account", pause_before_lock)
    assert send(visitor, body).status_code == 404
    with station() as db:
        assert db.scalar(select(ParkingSignal)) is None


@pytest.mark.parametrize("after_device_check", [False, True])
def test_unsubscribe_while_a_notification_reply_is_waiting(station, monkeypatch, after_device_check):
    owner, visitor = account(station, "revoked@local.test"), guest()
    body = ticket(create(owner))
    send(visitor, body).raise_for_status()
    phone, token = subscribe(owner)
    signal = phone.get(PHONE + "/events").json()["signals"][0]["id"]
    lock = parking.lock_account

    def unsubscribe(db):
        db.commit()
        bearer(token).post(PHONE + "/unsubscribe", json={}).raise_for_status()

    def interleave(db, owner_id):
        if not after_device_check:
            unsubscribe(db)
            return lock(db, owner_id)
        account_row = lock(db, owner_id)
        original = db.scalar

        def finish_device_check(query, *args, **kwargs):
            result = original(query, *args, **kwargs)
            if result == owner_id:
                # The device can remain signed in after its parking grant is removed.
                unsubscribe(db)
            return result

        monkeypatch.setattr(db, "scalar", finish_device_check)
        return account_row

    monkeypatch.setattr(parking, "lock_account", interleave)
    rejected = phone.post(PHONE + "/" + signal + "/reply", json={"answer": 0})
    assert rejected.status_code == 401 and rejected.json()["error"]["code"] == "PARKING_ACCESS_EXPIRED"
    assert visitor.post(PUBLIC + "/status", json=body).json()["state"] == "sent"
    assert len(owner.get(BASE + "/signals").json()["signals"]) == 1


def test_expiry_cleanup_account_deletion_and_no_secret_export(station, monkeypatch, tmp_path):
    owner = account(station, "expiry@local.test")
    visitor = guest()
    card = create(owner)
    body = ticket(card)
    send(visitor, body).raise_for_status()
    phone, token = subscribe(owner)
    with station.begin() as db:
        row = db.scalar(select(ParkingSignal))
        row.expires_at = now() - 1
        uid, sid = row.user_id, row.id
        exported = dict(dataops.export_rows(db, db.get(User, uid), now()))
        assert exported["parking"] == {"live": True, "version": 1}
        assert all(x not in str(exported) for x in (body["code"], body["guest"], token))
    assert visitor.post(PUBLIC + "/status", json=body).json() == {"state": "closed"}
    assert phone.post(PHONE + "/" + sid + "/reply", json={"answer": 1}).status_code == 404
    monkeypatch.setattr(dataops, "SessionLocal", station)
    monkeypatch.setenv("UKRYTIE_DELETION_LEDGER", str(tmp_path / "ledger"))
    dataops.sweep()
    with station() as db:
        assert db.get(ParkingSignal, sid) is None
    send(visitor, ticket(card)).raise_for_status()
    with station.begin() as db:
        dataops.pause_parking(db, uid)
    assert phone.get(PHONE + "/events").status_code == 401
    assert send(visitor, ticket(card)).status_code == 404
    with station.begin() as db:
        db.execute(delete(User).where(User.id == uid))
        assert not db.get(ParkingCard, uid)
        assert not db.scalar(select(ParkingSignal)) and not db.scalar(select(ParkingGrant))


def test_upgrade_preserves_existing_account_and_protects_printed_pass(monkeypatch, tmp_path):
    root = Path(__file__).resolve().parents[1]
    engine = create_engine("sqlite:///" + (tmp_path / "parking.db").as_posix())
    monkeypatch.setattr(database, "engine", engine)
    config = Config(str(root / "alembic.ini"))
    config.set_main_option("script_location", str(root / "migrations"))
    try:
        command.upgrade(config, "0013_twin_workspace")
        owner = uid()
        address = owner + "@local.test"
        with Session(engine) as db, db.begin():
            db.add(User(id=owner, email=seal(address, f"user:{owner}:email"),
                        email_digest=digest(address), password_hash="disabled-test", verified_at=now()))
        command.upgrade(config, "0014_parking")
        with Session(engine) as db, db.begin():
            assert db.get(User, owner).email_digest == digest(address)
            card = ParkingCard(user_id=owner)
            parking.issue(card)
            db.add(card)
            db.flush()
            old = parking.pass_info(card)
        with pytest.raises(RuntimeError, match="Refusing to discard parking"):
            command.downgrade(config, "0013_twin_workspace")
        with Session(engine) as db, db.begin():
            assert parking.pass_info(db.get(ParkingCard, owner)) == old
            db.delete(db.get(ParkingCard, owner))
        command.downgrade(config, "0013_twin_workspace")
        assert not any(name.startswith("parking_") for name in inspect(engine).get_table_names())
        with Session(engine) as db:
            assert db.get(User, owner).email_digest == digest(address)
    finally:
        engine.dispose()
