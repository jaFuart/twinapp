"""Android device proof tests use ephemeral keys; the server only sees a public key."""
import base64
import hmac
import struct
from concurrent.futures import ThreadPoolExecutor

import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from sqlalchemy import select

from app import android_login, dataops
from app.auth import COOKIE
from app.core import now
from app.models import Device, MobileLogin, ParkingGrant, User
from test_parking import PHONE, PUBLIC, create, guest, send, ticket
from test_parking_push import subscribe_long
from test_platform import API, PASSWORD, account, station

EMAIL = "device@local.test"
AUTH = API + "/auth"
START, RESUME = AUTH + "/android/challenge", AUTH + "/android/resume"


def client():
    phone = guest()
    phone.headers["User-Agent"] = "Twin-Android/1"
    return phone


def encode(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def enrollment(key):
    der = key.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    return {"email": EMAIL, "password": PASSWORD, "android_key": encode(der)}


def pair(station):
    dashboard = account(station, EMAIL)
    phone, key = client(), ec.generate_private_key(ec.SECP256R1())
    reply = phone.post(AUTH + "/login", json=enrollment(key))
    reply.raise_for_status()
    phone.headers["X-CSRF-Token"] = reply.json()["csrf_token"]
    return dashboard, phone, key, reply.json()["android_credential"]


def proof(key, credential, app=None):
    challenge = (app or client()).post(START, json={"credential": credential})
    challenge.raise_for_status()
    nonce = challenge.json()["challenge"]
    data = f"twin:android-login:v1:{credential}:{nonce}".encode()
    return {"credential": credential, "challenge": nonce,
            "signature": encode(key.sign(data, ec.ECDSA(hashes.SHA256())))}


def test_resume_after_expiry_rotates_session_without_step_up_or_reopening_vault(station):
    dashboard, phone, key, handle = pair(station)
    card = create(dashboard)
    alerts, raw = subscribe_long(phone)
    phone.post(AUTH + "/step-up", json={"password": PASSWORD}).raise_for_status()
    with station.begin() as db:
        device = db.get(Device, db.scalar(select(MobileLogin)).device_id)
        device.last_seen_at -= 2 * 86400
        device.created_at -= 35 * 86400
        device.notification_floor = 77
        device.notification_digest = "x" * 64
    assert phone.get(API + "/me").status_code == 401
    assert any("быстрый вход" in d["name"] for d in dashboard.get(API + "/me/sessions").json()["items"])
    new = client()
    body = proof(key, handle)
    logged = new.post(RESUME, json=body)
    assert logged.status_code == 200 and logged.headers["cache-control"] == "no-store"
    assert logged.json()["id"] == dashboard.get(API + "/me").json()["id"]
    assert phone.cookies.get(COOKIE) != new.cookies.get(COOKIE)
    assert phone.get(API + "/me").status_code == 401
    assert new.get(API + "/me").status_code == 200
    new.headers["X-CSRF-Token"] = logged.json()["csrf_token"]
    assert new.post(API + "/me/mfa/setup").status_code == 403
    assert client().post(RESUME, json=body).status_code == 401
    send(guest(), ticket(card)).raise_for_status()
    assert len(alerts.get(PHONE + "/events").json()["signals"]) == 1
    with station() as db:
        live = db.get(Device, device.id)
        assert not live.step_up_at and live.autofill_login_at is None
        assert live.notification_digest is None and live.notification_floor is None
        assert db.get(ParkingGrant, device.id)
        exported = dict(dataops.export_rows(db, db.get(User, live.user_id), now()))
        assert handle not in str(exported) and enrollment(key)["android_key"] not in str(exported)


def test_wrong_key_old_nonce_malformed_and_replayed_proof_rejected(station):
    _, phone, key, handle = pair(station)
    other = ec.generate_private_key(ec.SECP256R1())
    rejected = proof(other, handle)
    assert client().post(RESUME, json=rejected).json()["error"]["code"] == "DEVICE_PROOF_INVALID"
    assert client().post(RESUME, json=rejected).json()["error"]["code"] == "DEVICE_CHALLENGE_EXPIRED"
    old, valid = proof(key, handle), proof(key, handle)
    assert client().post(RESUME, json=old).status_code == 401
    assert client().post(RESUME, json={**valid, "signature": "!" * 99}).status_code in (400, 422)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: client().post(RESUME, json=valid).status_code, range(2)))
    assert sorted(results) == [200, 401]
    assert phone.get(API + "/me").status_code == 401


@pytest.mark.parametrize("event", ["challenge", "trust", "logout", "logout-all", "change", "revoked",
                                   "suspension", "deletion"])
def test_expiry_and_revocation_also_block_inflight_challenge(station, event):
    owner, phone, key, handle = pair(station)
    message = proof(key, handle)
    with station.begin() as db:
        grant = db.scalar(select(MobileLogin))
        if event == "challenge":
            grant.pending_until = now()
        if event == "trust":
            grant.expires_at = now()
        if event == "suspension":
            db.get(User, db.get(Device, grant.device_id).user_id).status = "abuse_suspended"
    if event == "logout":
        phone.post(AUTH + "/logout").raise_for_status()
    elif event == "revoked":
        owner.delete(API + "/me/sessions/" + grant.device_id).raise_for_status()
    elif event == "logout-all":
        owner.post(AUTH + "/step-up", json={"password": PASSWORD}).raise_for_status()
        owner.post(AUTH + "/logout-all").raise_for_status()
    elif event == "change":
        from app.auth import replace_password
        with station.begin() as db:
            replace_password(db, db.scalar(select(User)), "a-new-password-for-test-122")
    elif event == "deletion":
        with station.begin() as db:
            android_login.revoke(db, db.get(Device, grant.device_id).user_id)
    assert client().post(RESUME, json=message).status_code == 401
    assert client().post(START, json={"credential": handle}).status_code == (200 if event == "challenge" else 401)


def test_enrollment_requires_complete_mfa_and_mfa_changes_revoke(station):
    owner, phone, key, handle = pair(station)
    owner.post(AUTH + "/step-up", json={"password": PASSWORD}).raise_for_status()
    setup = owner.post(API + "/me/mfa/setup").json()
    mac = hmac.digest(base64.b32decode(setup["secret"]), struct.pack(">Q", now() // 30), "sha1")
    off = mac[-1] & 15
    code = f"{(int.from_bytes(mac[off:off+4], 'big') & 0x7fffffff) % 1000000:06d}"
    codes = owner.post(API + "/me/mfa/confirm", json={"token": setup["token"], "code": code}).json()["recovery_codes"]
    assert client().post(START, json={"credential": handle}).status_code == 401
    login = client()
    request = login.post(AUTH + "/login", json=enrollment(key)).json()
    assert request["mfa_required"] and "android_credential" not in request
    assert login.post(AUTH + "/login/mfa", json={"token": request["token"], "code": "invalid"}).status_code == 403
    with station() as db:
        assert not db.scalar(select(MobileLogin))
    done = login.post(AUTH + "/login/mfa", json={"token": request["token"], "code": codes[0]})
    done.raise_for_status()
    assert client().post(RESUME, json=proof(key, done.json()["android_credential"])).status_code == 200


def test_bad_public_key_wrong_client_and_password_do_not_enroll(station):
    account(station, EMAIL)
    body = enrollment(ec.generate_private_key(ec.SECP256R1()))
    assert guest().post(AUTH + "/login", json=body).status_code == 400
    assert client().post(AUTH + "/login", json={**body, "password": "no"}).status_code == 401
    assert client().post(AUTH + "/login", json={**body, "android_key": "x"*122}).status_code == 400
    bad_curve = enrollment(ec.generate_private_key(ec.SECP384R1()))
    assert client().post(AUTH + "/login", json=bad_curve).status_code in (400, 422)
    with station() as db:
        assert db.scalar(select(MobileLogin)) is None
