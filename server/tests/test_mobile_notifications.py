from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient
from sqlalchemy import select

from app import mail_service, mobile_notifications
from app.auth import COOKIE, SESSION_IDLE_TTL
from app.core import PUBLIC_URL, digest, now
from app.main import app
from app.models import Device, Identity, Message, User
from test_platform import API, PASSWORD, account, station
from test_registration_code import deliver

BASE = API + "/mobile/notifications"


def enable(owner):
    response = owner.post(BASE + "/subscribe", json={})
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    data = response.json()
    assert data["resumed"] is False
    return bearer(data["token"]), data["cursor"]


def bearer(token):
    return TestClient(app, base_url=PUBLIC_URL, headers={"Origin": PUBLIC_URL, "Authorization": "Bearer " + token})


def sign_in(email):
    client = TestClient(app, base_url=PUBLIC_URL, headers={"Origin": PUBLIC_URL, "User-Agent": "Ukrytie-Android/1"})
    login = client.post(API + "/auth/login", json={"email": email, "password": PASSWORD})
    login.raise_for_status()
    client.headers["X-CSRF-Token"] = login.json()["csrf_token"]
    return client


def events(reader, cursor):
    return reader.get(BASE + "/events", params={"cursor": cursor})


def card(owner, label="Книги"):
    return owner.post(API + "/identities", json={"label": label}).json()


def test_notification_baseline_order_replay_and_pagination(station, monkeypatch):
    stamp = now()
    monkeypatch.setattr(mail_service, "time_ns", lambda: stamp * 1_000_000_000)
    monkeypatch.setattr(mobile_notifications, "PAGE_SIZE", 1)
    owner = account(station, "inbox-notification@private.test")
    contact = card(owner)
    address = contact["email_alias"]["address"]
    deliver(station, address, subject="До подписки")
    old_id = owner.get(API + "/messages").json()["items"][0]["id"]
    # SMTP receipt precedes opt-in, but the message appears in the inbox afterwards.
    waiting = deliver(station, address, body="Код подтверждения: 001092", subject="Первое", queue=True)
    assert owner.post(BASE + "/subscribe", headers={"X-CSRF-Token": ""}, json={}).status_code == 403
    reader, baseline = enable(owner)
    assert events(reader, baseline).json() == {"items": [], "cursor": baseline, "has_more": False}
    assert events(reader, "0").status_code == 400
    assert events(owner, baseline).status_code == 401
    assert reader.get(API + "/identities").status_code == 401
    assert reader.get(BASE + "/code/" + old_id).status_code == 404
    assert events(reader, "-1").status_code == 422
    assert events(reader, str(2**63 - 1)).status_code == 400
    with station() as db:
        assert mail_service.materialize(db, waiting)
        assert not mail_service.materialize(db, waiting)
    deliver(station, address, subject="Второе", body="Код подтверждения: 001111 или 002222")
    first = events(reader, baseline).json()
    assert first["has_more"] and len(first["items"]) == 1
    item = first["items"][0]
    assert item == {"id": item["id"], "subject": "Первое", "identity_label": "Книги",
                    "received_at": stamp, "verification_code": "001092"}
    assert events(reader, baseline).json() == first
    assert reader.get(BASE + "/code/" + item["id"]).json() == {"verification_code": "001092"}
    last = events(reader, first["cursor"]).json()
    assert not last["has_more"] and last["items"][0]["subject"] == "Второе"
    assert last["items"][0]["verification_code"] is None
    assert reader.get(BASE + "/code/" + last["items"][0]["id"]).status_code == 404
    assert events(reader, last["cursor"]).json() == {"items": [], "cursor": last["cursor"], "has_more": False}
    assert all(not row["read"] for row in owner.get(API + "/messages").json()["items"])


def test_scoped_delivery_and_live_copy_checks(station):
    owner = account(station, "notify-scope@private.test")
    other = account(station, "notify-other@private.test")
    first, other_card = card(owner), card(other)
    reader, start = enable(owner)
    other_reader, other_start = enable(other)
    address = first["email_alias"]["address"]
    deliver(station, other_card["email_alias"]["address"])
    foreign_id = events(other_reader, other_start).json()["items"][0]["id"]
    assert reader.get(BASE + "/code/" + foreign_id).status_code == 404
    deliver(station, address, reason="quarantine")
    owner.patch(API + "/identities/" + first["id"] + "/email-settings", json={"version": 1, "muted": True}).raise_for_status()
    deliver(station, address)
    owner.patch(API + "/identities/" + first["id"] + "/email-settings", json={"version": 2, "muted": False}).raise_for_status()
    assert events(reader, start).json()["items"] == []
    deliver(station, address)
    message_id = events(reader, start).json()["items"][0]["id"]
    path = BASE + "/code/" + message_id
    for field, value, restored in [("muted", True, False), ("state", "disabled", "active")]:
        with station.begin() as db:
            setattr(db.get(Identity, first["id"]), field, value)
        assert reader.get(path).status_code == 404 and events(reader, start).json()["items"] == []
        with station.begin() as db:
            setattr(db.get(Identity, first["id"]), field, restored)
    for field, value, restored in [("direction", "out", "in"), ("state", "quarantine", "inbox"), ("expires_at", now()-1, now()+86400)]:
        with station.begin() as db:
            setattr(db.get(Message, message_id), field, value)
        assert reader.get(path).status_code == 404 and events(reader, start).json()["items"] == []
        with station.begin() as db:
            setattr(db.get(Message, message_id), field, restored)
    assert reader.get(path).json() == {"verification_code": "001234"}
    owner.delete(API + "/messages/" + message_id).raise_for_status()
    assert reader.get(path).status_code == 404 and events(reader, start).json()["items"] == []


def test_subscription_replacement_unsubscribe_and_expiration(station):
    owner = account(station, "notify-access@private.test")
    reader, cursor = enable(owner)
    new_reader, new_cursor = enable(owner)
    assert events(reader, cursor).status_code == 401
    assert reader.post(BASE + "/unsubscribe", json={}).status_code == 401
    assert events(new_reader, new_cursor).status_code == 200
    assert owner.post(BASE + "/unsubscribe", json={}).status_code == 401
    assert new_reader.post(BASE + "/unsubscribe", json={}).json() == {"removed": True}
    assert events(new_reader, new_cursor).status_code == 401
    reader, cursor = enable(owner)
    with station.begin() as db:
        sess = db.scalar(select(Device).where(Device.token_digest == digest("session:" + owner.cookies[COOKIE])))
        assert sess.notification_digest != reader.headers["Authorization"].removeprefix("Bearer ")
        sess.last_seen_at = now() - SESSION_IDLE_TTL
    assert events(reader, cursor).status_code == 401


def test_logout_invalidates_pending_code(station):
    owner = account(station, "notify-logout@private.test")
    reader, cursor = enable(owner)
    deliver(station, card(owner)["email_alias"]["address"])
    item = events(reader, cursor).json()["items"][0]
    assert owner.post(API + "/auth/logout", json={}).status_code == 200
    assert reader.get(BASE + "/code/" + item["id"]).status_code == 401
    assert events(reader, cursor).status_code == 401


def test_transfer_preserves_offline_mail_and_retries(station):
    email = "notify-transfer@private.test"
    first = account(station, email)
    address = card(first)["email_alias"]["address"]
    deliver(station, address, subject="До включения")
    reader, start = enable(first)
    deliver(station, address, subject="Первое")
    page = events(reader, start).json()
    deliver(station, address, subject="Второе")
    second = sign_in(email)
    params = {"previous_token": reader.headers["Authorization"].removeprefix("Bearer "), "previous_cursor": page["cursor"]}
    result = second.post(BASE + "/subscribe", json=params).json()
    assert result["resumed"] and result["cursor"] == page["cursor"]
    assert result == second.post(BASE + "/subscribe", json=params).json()
    active = bearer(result["token"])
    assert events(reader, start).status_code == 401
    assert events(active, "0").status_code == 400
    assert [row["subject"] for row in events(active, result["cursor"]).json()["items"]] == ["Второе"]
    code = BASE + "/code/" + page["items"][0]["id"]
    assert active.get(code).json() == {"verification_code": "001234"}
    active.post(BASE + "/unsubscribe", json={}).raise_for_status()
    reset = second.post(BASE + "/subscribe", json=params).json()
    assert not reset["resumed"] and int(reset["cursor"]) == int(result["cursor"]) + 1
    assert bearer(reset["token"]).get(code).status_code == 404


def test_transfer_rejects_foreign_and_out_of_bounds_proof(station):
    email = "notify-own-transfer@private.test"
    first = account(station, email)
    reader, position = enable(first)
    deliver(station, card(first)["email_alias"]["address"])
    params = {"previous_token": reader.headers["Authorization"].removeprefix("Bearer "), "previous_cursor": position}
    second = sign_in(email)
    assert second.post(BASE + "/subscribe", json={"previous_cursor": position}).status_code == 422
    assert second.post(BASE + "/subscribe", json={"previous_token": params["previous_token"]}).status_code == 422
    other = account(station, "notify-foreign-transfer@private.test")
    result = other.post(BASE + "/subscribe", json=params).json()
    assert not result["resumed"] and events(bearer(result["token"]), result["cursor"]).json()["items"] == []
    assert events(reader, position).status_code == 200
    result = second.post(BASE + "/subscribe", json=dict(params, previous_cursor="9999")).json()
    assert not result["resumed"] and result["cursor"] == "1"
    assert len(events(reader, position).json()["items"]) == 1


def test_suspension_and_revocation_from_cabinet(station):
    email = "notify-revoke@private.test"
    cabinet = account(station, email)
    phone = sign_in(email)
    reader, cursor = enable(phone)
    with station.begin() as db:
        owner_id = db.scalar(select(Device.user_id).where(Device.token_digest == digest("session:" + phone.cookies[COOKIE])))
        db.get(User, owner_id).status = "suspended"
    assert events(reader, cursor).status_code == 401
    with station.begin() as db:
        db.get(User, owner_id).status = "active"
    devices = cabinet.get(API + "/me/sessions").json()["items"]
    device_id = next(item["id"] for item in devices if not item["current"])
    cabinet.delete(API + "/me/sessions/" + device_id).raise_for_status()
    assert events(reader, cursor).status_code == 401


def test_overlapping_workers_do_not_drop_events(station):
    owner = account(station, "notify-workers@private.test")
    address = card(owner)["email_alias"]["address"]
    reader, cursor = enable(owner)
    spools = [deliver(station, address, subject=str(i), queue=True) for i in range(4)]
    def finish(spool):
        with station() as db:
            return mail_service.materialize(db, spool)
    with ThreadPoolExecutor(max_workers=4) as pool:
        assert all(pool.map(finish, reversed(spools)))
    result = events(reader, cursor).json()
    assert sorted(row["subject"] for row in result["items"]) == ["0", "1", "2", "3"]
    assert int(result["cursor"]) == int(cursor) + 4
