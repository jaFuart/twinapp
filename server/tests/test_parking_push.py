"""Long-lived parking capability, queue and FCM wire contract. No calls to Google."""
import json
from concurrent.futures import ThreadPoolExecutor
from email.utils import formatdate
from types import SimpleNamespace

import pytest
from sqlalchemy import select, delete

from app import dataops, parking, parking_push as push
from app.core import now, open_seal
from app.models import Device, ParkingGrant, ParkingPush, ParkingPushHealth, ParkingSignal, User
from test_platform import API, account, station
from test_parking import BASE, PHONE, PUBLIC, bearer, create, guest, send, sign_in, subscribe, ticket

PROJECT = "twin-test-1234"
CONFIG = {"project": PROJECT, "app_id": "1:123456789:android:0a0123456789abcd", "api_key": "AIza" + "t" * 35}
REG = "test-installation:" + "A" * 130
BOUND = {"project": PROJECT, "token": REG}
ADDRESS = "notify@local.test"


@pytest.fixture
def configured(monkeypatch):
    for key, value in CONFIG.items():
        monkeypatch.setenv("UKRYTIE_FCM_" + key.upper(), value)


def subscribe_long(client, prior=None):
    subscribed = client.post(PHONE + "/subscribe", json={"persistent": True, "previous_token": prior})
    subscribed.raise_for_status()
    assert subscribed.json()["persistent"] is True
    raw = subscribed.json()["token"]
    return bearer(raw), raw


def granted(station):
    dashboard = account(station, ADDRESS)
    card = create(dashboard)
    mobile = sign_in(ADDRESS)
    phone, raw = subscribe_long(mobile)
    return dashboard, card, mobile, phone, raw


def registered(station):
    dashboard, card, mobile, phone, raw = granted(station)
    phone.post(PHONE + "/push", json=BOUND).raise_for_status()
    return dashboard, card, mobile, phone, raw


def expire_login(station):
    with station.begin() as db:
        device = db.get(Device, db.scalar(select(ParkingGrant)).device_id)
        device.created_at = now() - 35 * 86400
        device.last_seen_at = now() - 2 * 86400
        return device.id


def sweep(station, tmp_path, monkeypatch):
    monkeypatch.setattr(dataops, "SessionLocal", station)
    monkeypatch.setenv("UKRYTIE_DELETION_LEDGER", str(tmp_path / "ledger"))
    dataops.sweep()


def test_expired_login_still_receives_and_replies_but_cannot_open_vault_or_mail(
        station, tmp_path, monkeypatch, configured):
    dashboard, card, mobile, phone, raw = registered(station)
    device_id = expire_login(station)
    sweep(station, tmp_path, monkeypatch)
    assert mobile.get(API + "/me").status_code == 401
    for path in (API + "/me", API + "/identities", BASE + "/card", BASE + "/signals",
                 API + "/mobile/notifications/events?cursor=0"):
        assert phone.get(path).status_code == 401
    visitor, check = guest(), ticket(card)
    send(visitor, check).raise_for_status()
    feed = phone.get(PHONE + "/events").json()
    assert feed["persistent"] and feed["push"] and feed["firebase"] == CONFIG
    assert raw not in str(feed) and REG not in str(feed)
    sid = feed["signals"][0]["id"]
    assert phone.post(PHONE + "/" + sid + "/reply", json={"answer": 0}).json() == {"ok": True}
    assert visitor.post(PUBLIC + "/status", json=check).json()["state"] == "answered"
    assert mobile.get(API + "/me").status_code == 401
    devices = dashboard.get(API + "/me/sessions").json()["items"]
    assert any(d["id"] == device_id and "только парковка" in d["name"] and not d["current"] for d in devices)
    dashboard.delete(API + "/me/sessions/" + device_id).raise_for_status()
    assert phone.get(PHONE + "/events").status_code == 401
    with station() as db:
        assert not db.get(ParkingGrant, device_id) and not db.scalar(select(ParkingPush))


def test_opt_in_rolling_window_expiry_and_legacy(station, tmp_path, monkeypatch):
    dashboard, card, mobile, phone, raw = granted(station)
    legacy, _ = subscribe(dashboard)
    with station.begin() as db:
        grant = db.scalar(select(ParkingGrant).where(ParkingGrant.expires_at.is_not(None)))
        initial = grant.expires_at
        assert now() + 89 * 86400 <= initial <= now() + 90 * 86400
        stamp = db.get(Device, grant.device_id).last_seen_at
        old = db.scalar(select(ParkingGrant).where(ParkingGrant.expires_at.is_(None)))
        db.get(Device, old.device_id).last_seen_at -= 2 * 86400
    assert legacy.get(PHONE + "/events").status_code == 401
    assert phone.get(PHONE + "/events").status_code == 200
    with station.begin() as db:
        latest = db.get(ParkingGrant, grant.device_id)
        assert latest.expires_at == initial
        latest.expires_at -= 8 * 86400
    assert phone.get(PHONE + "/events").status_code == 200
    with station.begin() as db:
        latest = db.get(ParkingGrant, grant.device_id)
        assert latest.expires_at >= initial
        assert db.get(Device, grant.device_id).last_seen_at == stamp
        latest.expires_at = now()
    assert phone.get(PHONE + "/events").status_code == 401
    assert phone.post(PHONE + "/push", json=BOUND).status_code == 401
    sweep(station, tmp_path, monkeypatch)
    with station() as db:
        assert db.scalar(select(ParkingGrant)) is None


def test_fallback_when_unconfigured_and_worker_health(station, monkeypatch):
    monkeypatch.delenv("UKRYTIE_FCM_PROJECT", raising=False)
    owner, card, mobile, phone, _ = granted(station)
    feed = phone.get(PHONE + "/events").json()
    assert not feed["push"] and not feed["ready"] and feed["firebase"] is None
    assert phone.post(PHONE + "/push", json=BOUND).status_code == 409
    for field in CONFIG:
        monkeypatch.setenv("UKRYTIE_FCM_" + field.upper(), CONFIG[field])
    monkeypatch.setenv("UKRYTIE_FCM_API_KEY", "bad")
    assert not parking.android_config()
    monkeypatch.setenv("UKRYTIE_FCM_API_KEY", CONFIG["api_key"])
    legacy, _ = subscribe(owner)
    assert legacy.post(PHONE + "/push", json=BOUND).status_code == 409
    assert "firebase" not in legacy.get(PHONE + "/events").json()
    assert not phone.get(PHONE + "/events").json()["ready"]
    auth = SimpleNamespace(token_state=push.TokenState.FRESH)
    push.heartbeat(push.Firebase(PROJECT, auth), station)
    assert phone.get(PHONE + "/events").json()["ready"]
    with station.begin() as db:
        db.get(ParkingPushHealth, PROJECT).last_seen_at -= 100
    assert not phone.get(PHONE + "/events").json()["ready"]
    assert phone.post(PHONE + "/push", json={**BOUND, "project": "wrong-project"}).status_code == 409
    assert phone.post(PHONE + "/push", json={**BOUND, "token": REG + " \n"}).status_code in (400, 422)
    assert phone.post(PHONE + "/push", json={**BOUND, "token": "short"}).status_code in (400, 422)
    assert mobile.post(PHONE + "/push", json=BOUND).status_code == 401


def test_encrypted_single_installation_rotation_and_account_isolation(station, configured):
    owner, card, mobile, phone, raw = registered(station)
    other = account(station, "neighbour@local.test")
    create(other)
    second, _ = subscribe_long(other)
    assert phone.post(PHONE + "/push", json=BOUND).status_code == 200
    duplicate = second.post(PHONE + "/push", json=BOUND)
    assert duplicate.status_code == 409 and duplicate.json()["error"]["code"] == "PARKING_PUSH_RENEW"
    with station() as db:
        item = db.scalar(select(ParkingGrant).where(ParkingGrant.push_token.is_not(None)))
        assert REG not in item.push_token and item.push_digest != REG
        assert open_seal(item.push_token, "parking:push:" + item.device_id) == REG
        owner_id = db.get(Device, item.device_id).user_id
        exported = dict(dataops.export_rows(db, db.get(User, owner_id), now()))
        assert all(value not in str(exported) for value in (REG, raw, item.push_digest, item.push_token))
    assert phone.post(PHONE + "/push", json={**BOUND, "token": REG+"changed"}).status_code == 200
    assert second.post(PHONE + "/push", json=BOUND).status_code == 200
    new, _ = subscribe_long(sign_in(ADDRESS), raw)
    assert phone.get(PHONE + "/events").status_code == 401
    assert not new.get(PHONE + "/events").json()["push"]
    assert second.get(PHONE + "/events").json()["push"]


class Sender:
    project = PROJECT

    def __init__(self, state="accepted", retry=0):
        self.calls = []
        self.result = push.Result(state, retry)

    def send(self, token, expires):
        self.calls.append((token, expires))
        if self.result.state == "offline":
            raise TimeoutError("do not log " + token)
        return self.result


def test_duplicate_guest_submission_creates_one_wake_per_registered_device(station, configured):
    owner, card, mobile, phone, raw = registered(station)
    second, _ = subscribe_long(sign_in(ADDRESS))
    second.post(PHONE + "/push", json={**BOUND, "token": REG + "2"}).raise_for_status()
    subscribe_long(owner)
    visitor, check = guest(), ticket(card)
    for _ in range(2):
        send(visitor, check).raise_for_status()
    sender = Sender()
    with ThreadPoolExecutor(max_workers=3) as pool:
        result = list(pool.map(lambda _: push.deliver_one(sender, station), range(3)))
    assert result.count(True) == 2 and result.count(False) == 1
    assert sorted(t for t, _ in sender.calls) == [REG, REG + "2"]
    assert all(now() < expiry <= now() + parking.DIALOG_TTL for _, expiry in sender.calls)
    assert not push.deliver_one(sender, station)


@pytest.mark.parametrize("event", ["answered", "closed", "pause", "revoked", "expired", "suspended",
                                   "unsubscribe", "logout", "deleted", "logout-all"])
def test_worker_filters_stale_or_revoked_before_dispatch(station, configured, event):
    owner, card, mobile, phone, _ = registered(station)
    visitor, check = guest(), ticket(card)
    send(visitor, check).raise_for_status()
    with station.begin() as db:
        job = db.scalar(select(ParkingPush))
        assert job is not None
        signal = db.get(ParkingSignal, job.signal_id)
        if event == "expired":
            signal.expires_at = now()
        if event == "suspended":
            db.get(User, signal.user_id).status = "pending_deletion"
        if event == "deleted":
            db.execute(delete(User).where(User.id == signal.user_id))
    if event == "answered":
        phone.post(PHONE + "/" + job.signal_id + "/reply", json={"answer": 1}).raise_for_status()
    elif event == "closed":
        visitor.post(PUBLIC + "/close", json=check).raise_for_status()
    elif event == "pause":
        owner.post(BASE + "/card/switch", json={"version": card["version"], "live": False}).raise_for_status()
    elif event == "revoked":
        owner.delete(API + "/me/sessions/" + job.device_id).raise_for_status()
    elif event == "unsubscribe":
        phone.post(PHONE + "/unsubscribe", json={}).raise_for_status()
    elif event == "logout":
        mobile.post(API + "/auth/logout", json={}).raise_for_status()
    elif event == "logout-all":
        from test_platform import PASSWORD
        owner.post(API + "/auth/step-up", json={"password": PASSWORD}).raise_for_status()
        owner.post(API + "/auth/logout-all", json={}).raise_for_status()
    sender = Sender()
    push.deliver_one(sender, station)
    assert sender.calls == [] and not push.deliver_one(sender, station)


@pytest.mark.parametrize("state", ["unregistered", "rejected", "retry", "offline"])
def test_error_policy_and_backoff(station, configured, state, caplog):
    owner, card, mobile, phone, _ = registered(station)
    send(guest(), ticket(card)).raise_for_status()
    sender = Sender(state, 112)
    assert push.deliver_one(sender, station)
    assert not push.deliver_one(sender, station)
    assert REG not in caplog.text
    with station.begin() as db:
        grant = db.scalar(select(ParkingGrant))
        job = db.scalar(select(ParkingPush))
        assert (grant.push_token is None) == (state == "unregistered")
        if state in ("offline", "retry"):
            assert job.attempts == 1 and job.due_at >= now() + (8 if state == "offline" else 110)
            job.due_at = now()
            db.get(ParkingSignal, job.signal_id).expires_at = now() + 4
        else:
            assert job is None
    push.deliver_one(sender, station)
    with station() as db:
        assert db.scalar(select(ParkingPush)) is None


def test_changed_registration_survives_old_response(station, configured):
    owner, card, _, phone, _ = registered(station)
    send(guest(), ticket(card)).raise_for_status()

    def rotate(token, expiry):
        phone.post(PHONE + "/push", json={**BOUND, "token": token + "2"}).raise_for_status()
        return push.Result("unregistered")

    assert push.deliver_one(SimpleNamespace(project=PROJECT, send=rotate), station)
    sender = Sender()
    assert push.deliver_one(sender, station) and sender.calls[0][0] == REG + "2"
    assert phone.get(PHONE + "/events").json()["push"]


def response(status=200, data=None, headers=None):
    return SimpleNamespace(status=status, headers=headers or {}, data=json.dumps(data).encode())


def test_wake_payload_has_no_signal_or_personal_data_and_fresh_ttl(monkeypatch):
    sent = []
    auth = SimpleNamespace(token_state=push.TokenState.FRESH, token="initial")

    def transport(host, path, body, headers):
        assert host == "fcm.googleapis.com" and path == "/v1/projects/" + PROJECT + "/messages:send"
        assert headers["Authorization"] == "Bearer " + auth.token
        sent.append(json.loads(body))
        return response(401) if len(sent) == 1 else response(200, {"name": "accepted"})

    def refresh(request):
        assert request is push.oauth_request
        auth.token = "renewed"

    auth.refresh = refresh
    monkeypatch.setattr(push, "post", transport)
    monkeypatch.setattr(push, "now", lambda: 1_000)
    sender = push.Firebase(PROJECT, auth)
    assert sender.send(REG, 1100).state == "accepted"
    assert auth.token == "renewed" and len(sent) == 2
    assert sent[0] == sent[1] == {"message": {"token": REG, "data": {"kind": "parking.sync.v1"},
        "android": {"priority": "HIGH", "ttl": "100s", "collapse_key": "parking",
                    "restricted_package_name": "ru.ukrytie.mobile"}}}
    assert sender.send(REG, 1000).state == "expired" and len(sent) == 2


def test_classification_and_retry_after(monkeypatch):
    detail = {"@type": "type.googleapis.com/google.firebase.fcm.v1.FcmError", "errorCode": "UNREGISTERED"}
    error = {"error": {"details": [detail]}}
    assert push.classify(response(404, error)).state == "unregistered"
    for status in (400, 403, 404):
        assert push.classify(response(status, {})).state == "rejected"
    assert push.classify(response(429)).retry_after >= 60
    assert push.classify(response(503, headers={"retry-after": "120"})).retry_after == 120
    monkeypatch.setattr(push, "now", lambda: 10000)
    assert push.retry_delay({"Retry-After": formatdate(10080, usegmt=True)}) == 80
    assert push.retry_delay({"Retry-After": "bad"}) == 0
    assert push.classify(SimpleNamespace(status=200, headers={}, data=b"bad")).state == "retry"
    assert push.classify(response(401, error)).state == "retry"


def test_rejects_mismatched_google_credentials_or_redirect():
    info = {"type": "service_account", "project_id": PROJECT, "token_uri": push.OAUTH,
            "client_email": "push@" + PROJECT + ".iam.gserviceaccount.com"}
    for changes in ({"type": "user"}, {"project_id": "another"}, {"token_uri": "https://example.invalid"},
                    {"client_email": "other@example.invalid"}, {"universe_domain": "example.invalid"}):
        with pytest.raises(ValueError, match="Unexpected FCM"):
            push.credentials({**info, **changes}, PROJECT)
    with pytest.raises(ValueError, match="Unexpected token"):
        push.oauth_request("https://example.invalid/token")
    with pytest.raises(ValueError, match="Unexpected token"):
        push.oauth_request(push.OAUTH, "GET")
