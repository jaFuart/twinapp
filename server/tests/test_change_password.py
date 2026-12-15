import base64
import hmac
import struct
from concurrent.futures import ThreadPoolExecutor

from sqlalchemy import select

from app.core import now
from app.models import Delivery
from test_extension import pair, site
from test_platform import API, PASSWORD, account, station, ticket
from test_receive_only import browser, invite
from vault_client import KEY_ID, box, decrypt, enable


CHANGE = API + "/me/password"
LOGIN = API + "/auth/login"
UPDATED = "Новая длинная тестовая фраза 2026"


def sign_in(email, password=PASSWORD):
    client = browser()
    session = client.post(LOGIN, json={"email": email, "password": password})
    assert session.status_code == 200
    client.headers["X-CSRF-Token"] = session.json()["csrf_token"]
    return client


def test_pilot_change_rotates_devices_and_keeps_encrypted_cards(station, monkeypatch):
    payload = invite(station, monkeypatch)
    email = browser().post(API + "/auth/invitation", json=payload).json()["login"]
    owner, other = sign_in(email), sign_in(email)
    extension = pair(owner)
    original_csrf = owner.headers["X-CSRF-Token"]
    assert owner.post(API + "/auth/step-up", json={"password": PASSWORD}).is_success
    enable(owner)
    card = owner.post(API + "/identities", json={"label": "Пример"}).json()
    path = API + "/identities/" + card["id"] + "/vault"
    encrypted = box(card["id"], 1, "test site password")
    assert owner.patch(path, json={"version": 0, "box": encrypted}).is_success
    change = {"password": PASSWORD, "new_password": UPDATED}
    assert owner.post(CHANGE, json=change, headers={"X-CSRF-Token": "invalid"}).status_code == 403
    assert owner.post(CHANGE, json={**change, "password": "incorrect"}).status_code == 403
    assert owner.post(CHANGE, json={**change, "new_password": PASSWORD}).status_code == 422
    weak = owner.post(CHANGE, json={**change, "new_password": "short"})
    assert weak.status_code == 422 and "short" not in weak.text
    assert other.get(API + "/me").is_success and site(extension, "lookup").is_success
    result = owner.post(CHANGE, json=change)
    assert result.status_code == 200 and result.json()["csrf_token"] != original_csrf
    assert PASSWORD not in result.text and UPDATED not in result.text
    assert other.get(API + "/me").status_code == 401
    assert site(extension, "lookup").status_code == 401
    assert browser().post(LOGIN, json={"email": email, "password": PASSWORD}).status_code == 401
    assert owner.post(API + "/auth/step-up", json={"password": UPDATED}).status_code == 403
    owner.headers["X-CSRF-Token"] = result.json()["csrf_token"]
    assert owner.post(API + "/auth/step-up", json={"password": UPDATED}).is_success
    assert owner.get(API + "/vault/key").json()["key_id"] == KEY_ID
    assert decrypt(owner.get(path).json()["box"])[0]["value"] == "test site password"
    assert sign_in(email, UPDATED).get(API + "/me").is_success
    with station() as db:
        assert db.scalar(select(Delivery)) is None


def test_change_requires_second_factor_and_cancels_pending_reset(station):
    email = "change@home.test"
    owner = account(station, email)
    assert owner.post(API + "/auth/step-up", json={"password": PASSWORD}).is_success
    setup = owner.post(API + "/me/mfa/setup").json()
    mac = hmac.digest(base64.b32decode(setup["secret"]), struct.pack(">Q", now() // 30), "sha1")
    i = mac[-1] & 15
    code = f"{(int.from_bytes(mac[i:i + 4], 'big') & 0x7fffffff) % 1000000:06d}"
    recovery = owner.post(API + "/me/mfa/confirm", json={"token": setup["token"], "code": code}).json()
    assert owner.post(API + "/auth/password-reset/request", json={"email": email}).is_success
    reset = ticket(station, email, "reset")
    change = {"password": PASSWORD, "new_password": UPDATED}
    assert owner.post(CHANGE, json=change).json()["error"]["code"] == "MFA_REQUIRED"
    assert owner.post(CHANGE, json={**change, "code": code}).status_code == 403
    one_time = recovery["recovery_codes"][0]
    changed = owner.post(CHANGE, json={**change, "code": one_time})
    assert changed.status_code == 200
    owner.headers["X-CSRF-Token"] = changed.json()["csrf_token"]
    assert owner.get(API + "/me").json()["mfa_enabled"]
    assert owner.post(API + "/auth/step-up", json={"password": UPDATED, "code": one_time}).status_code == 403
    assert owner.post(API + "/auth/password-reset/confirm",
                      json={"token": reset, "password": PASSWORD}).status_code == 400


def test_two_sessions_cannot_both_replace_the_same_password(station):
    email = "race@home.test"
    clients = [account(station, email), sign_in(email)]

    def update(index):
        body = {"password": PASSWORD, "new_password": UPDATED + str(index)}
        return clients[index].post(CHANGE, json=body).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(update, [0, 1]))
    assert sorted(outcomes) == [200, 401]
    assert sign_in(email, UPDATED + str(outcomes.index(200))).get(API + "/me").is_success
