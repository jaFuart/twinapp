from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

from sqlalchemy import func, select

from app import extension_credentials
from app.core import fail
from app.models import AndroidAutofillBinding, Identity, Tombstone
from app.vault import IdentityVault
from test_extension import pair
from test_extension_credentials import ROOT as EXTENSION_ROOT, saved_card, unlock
from test_extension_registration import OTHER, SECRET
from test_mobile_autofill import NATIVE, WEB, call, stepped
from test_platform import API, account, station
from vault_client import KEY_ID, box, decrypt


NEW = {"state": "new", "key_id": KEY_ID, "version": 0}


def register(owner, target, password=SECRET, **selection):
    if "box" not in selection:
        ident = selection.get("expected_id")
        selection["box"] = box(ident or str(uuid4()), 2 if ident else 1, password)
    return call(owner, "registration", {**target, **selection})


def status(owner, target):
    return call(owner, "registration-status", target)


def test_registration_address_length_is_atomic_for_new_and_existing_aliases(station):
    owner = account(station, "generate-address-length@local.test")
    stepped(owner)
    with station() as db:
        reservations = db.scalar(select(func.count()).select_from(Tombstone))
    for fields in ({"max_address_length": 0}, {"min_address_length": 254}):
        response = register(owner, NATIVE, **fields)
        assert response.status_code == 422 and response.json()["error"]["code"] == "ADDRESS_LENGTH_UNSUPPORTED"
        assert status(owner, NATIVE).json() == NEW
    for fields in ({"min_address_length": -1}, {"max_address_length": 255},
                   {"min_address_length": 30, "max_address_length": 20}):
        assert register(owner, NATIVE, **fields).status_code == 422
    assert owner.get(API + "/identities").json()["quota"]["used"] == 0
    with station() as db:
        assert db.scalar(select(func.count()).select_from(Tombstone)) == reservations

    ident, address = saved_card(owner, "Сайт")
    size = len(address)
    original = owner.get(API + "/identities/" + ident).json()
    vault_path = API + "/identities/" + ident + "/vault"
    original_vault = owner.get(vault_path).json()
    response = register(owner, WEB, expected_id=ident, min_address_length=size + 1)
    assert response.status_code == 422 and response.json()["error"]["code"] == "ADDRESS_LENGTH_UNSUPPORTED"
    assert owner.get(API + "/identities/" + ident).json() == original
    assert owner.get(vault_path).json() == original_vault
    assert status(owner, WEB).json() == {"state": "empty", "id": ident, "address": address, "key_id": KEY_ID, "version": 1}
    bounds = {"min_address_length": size, "max_address_length": size, "box": box(ident, 2, SECRET)}
    assert register(owner, WEB, expected_id=ident, **bounds).json()["status"] == "saved"
    assert register(owner, WEB, expected_id=ident, **bounds).json()["status"] == "unchanged"
    assert owner.get(API + "/identities").json()["quota"]["used"] == 1


def test_native_registration_atomic_retry_and_exact_target(station):
    owner = account(station, "generate-app@local.test")
    outsider = account(station, "generate-app-outsider@local.test")
    stepped(owner)
    stepped(outsider)
    assert status(owner, NATIVE).json() == NEW
    packet = box(str(uuid4()), 1, SECRET)
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda _: register(owner, NATIVE, app_label="Магазин", box=packet).json(), range(2)))
    assert sorted(result["status"] for result in results) == ["created", "unchanged"]
    ident, address = results[0]["id"], results[0]["address"]
    assert all(result["id"] == ident and result["address"] == address for result in results)
    response = status(owner, NATIVE)
    assert response.json() == {"state": "saved", "id": ident, "address": address, "key_id": KEY_ID, "version": 1, "box": packet}
    assert response.headers["Cache-Control"] == "no-store"
    assert owner.get(API + "/identities/" + ident).json()["label"] == "Магазин"
    assert call(owner, "fill", NATIVE, ident).json() == {"address": address, "login": address, "box": packet}
    assert call(owner, "bindings", {}, ident).json() == {"items": [NATIVE]}
    assert register(owner, NATIVE, OTHER, expected_id=ident).json()["error"]["code"] == "REGISTRATION_CHANGED"
    assert register(owner, NATIVE, app_label="Повтор", box=packet).json()["status"] == "unchanged"
    assert owner.get(API + "/identities/" + ident).json()["label"] == "Магазин"
    for different in [WEB, dict(NATIVE, cert_sha256="b2" * 32), dict(NATIVE, package_name="com.other.shop")]:
        assert status(owner, different).json() == NEW
        assert register(owner, different, expected_id=ident).status_code == 409
        assert call(owner, "fill", different, ident).status_code == 404
    assert status(outsider, NATIVE).json() == NEW
    assert register(outsider, NATIVE, expected_id=ident).status_code == 409
    assert owner.get(API + "/identities").json()["quota"]["used"] == 1
    with station() as db:
        row = db.get(IdentityVault, ident)
        assert row.version == 1 and SECRET not in row.contents


def test_native_reuse_requires_single_compatible_card_and_current_binding(station):
    owner = account(station, "generate-existing-app@local.test")
    stepped(owner)
    ident, address = saved_card(owner, "Моя карточка", site="")
    call(owner, "bind", NATIVE, ident).raise_for_status()
    empty = {"state": "empty", "id": ident, "address": address, "key_id": KEY_ID, "version": 1}
    assert status(owner, NATIVE).json() == empty
    assert register(owner, NATIVE).json()["error"]["code"] == "REGISTRATION_CHANGED"
    other_target = dict(NATIVE, package_name="com.second.app")
    call(owner, "bind", other_target, ident).raise_for_status()
    unavailable = {"state": "unavailable", "reason": "different_login", "key_id": KEY_ID, "version": 0}
    assert status(owner, NATIVE).json() == unavailable
    assert register(owner, NATIVE, expected_id=ident).status_code == 409
    call(owner, "unbind", other_target, ident).raise_for_status()
    second, _ = saved_card(owner, "Второй", site="", login="custom-login")
    call(owner, "bind", NATIVE, second).raise_for_status()
    assert status(owner, NATIVE).json() == dict(unavailable, reason="ambiguous")
    call(owner, "unbind", NATIVE, ident).raise_for_status()
    assert status(owner, NATIVE).json() == unavailable
    assert register(owner, NATIVE, expected_id=ident).status_code == 409
    call(owner, "unbind", NATIVE, second).raise_for_status()
    call(owner, "bind", NATIVE, ident).raise_for_status()
    packet = box(ident, 2, SECRET)
    assert register(owner, NATIVE, expected_id=ident, box=packet).json() == {"status": "saved", "id": ident, "address": address}
    assert owner.get(API + "/identities/" + ident + "/vault").json() == {
        "version": 2, "username": address, "has_totp": True, "password_count": 1, "box": packet}
    card = owner.get(API + "/identities/" + ident).json()
    owner.patch(API + "/identities/" + ident + "/email-settings",
                json={"state": "disabled", "version": card["version"]}).raise_for_status()
    assert status(owner, NATIVE).json() == dict(unavailable, reason="inactive")
    assert register(owner, NATIVE, expected_id=ident).status_code == 409


def test_android_and_chrome_registration_share_one_web_card_on_exact_origin(station):
    owner = account(station, "generate-web-app@local.test")
    stepped(owner)
    client = pair(owner)
    target = {"origin": WEB["origin"] + ":8443"}
    grant = unlock(client, target["origin"]).json()["grant"]
    assert status(owner, target).json() == NEW
    packet = box(str(uuid4()), 1, SECRET)
    with ThreadPoolExecutor(2) as pool:
        a = pool.submit(register, owner, target, box=packet)
        b = pool.submit(client.post, EXTENSION_ROOT + "registration", json={**target, "grant": grant, "box": packet})
        results = [job.result().json() for job in (a, b)]
    assert sorted(result["status"] for result in results) == ["created", "unchanged"]
    ident, address = results[0]["id"], results[0]["address"]
    assert results[1]["id"] == ident and results[1]["address"] == address
    assert status(owner, target).json() == {"state": "saved", "id": ident, "address": address, "key_id": KEY_ID, "version": 1, "box": packet}
    assert status(owner, WEB).json() == NEW
    assert register(owner, WEB, expected_id=ident).status_code == 409
    empty, _ = saved_card(owner, "Сайт")
    call(owner, "bind", NATIVE, empty).raise_for_status()
    for destination in (NATIVE, WEB):
        assert status(owner, destination).json() == {"state": "unavailable", "reason": "different_login", "key_id": KEY_ID, "version": 0}
        assert register(owner, destination, expected_id=empty).status_code == 409
    call(owner, "unbind", NATIVE, empty).raise_for_status()
    assert register(owner, WEB, expected_id=empty).json()["id"] == empty
    assert decrypt(call(owner, "fill", WEB, empty).json()["box"])[0]["value"] == SECRET


def test_registration_auth_validation_quota_and_rollback(station, monkeypatch):
    owner = account(station, "generate-rollback-app@local.test")
    for operation in (lambda: status(owner, NATIVE), lambda: register(owner, NATIVE)):
        assert operation().json()["error"]["code"] == "STEP_UP_REQUIRED"
    stepped(owner)
    csrf = owner.headers.pop("X-CSRF-Token")
    assert register(owner, NATIVE).status_code == 403
    assert status(owner, NATIVE).status_code == 403
    owner.headers["X-CSRF-Token"] = csrf
    for fields in ({"grant": "extension"}, {"app_label": " A\n"}, WEB):
        assert register(owner, NATIVE, **fields).status_code == 422
    assert call(owner, "registration", dict(NATIVE, password=SECRET)).status_code == 422
    assert register(owner, NATIVE, box={}).status_code == 422
    assert status(owner, dict(NATIVE, password=SECRET)).status_code == 422

    def counts():
        with station() as db:
            return [db.scalar(select(func.count()).select_from(table))
                    for table in (Tombstone, Identity, IdentityVault, AndroidAutofillBinding)]

    def reject(*args):
        fail(503, "TEST_FAILURE", "Временная ошибка сохранения")

    before = counts()
    with monkeypatch.context() as patch:
        patch.setattr(extension_credentials, "store_vault", reject)
        assert register(owner, NATIVE).status_code == 503
    assert counts() == before
    assert owner.get(API + "/identities").json()["quota"]["used"] == 0
    for i in range(3):
        owner.post(API + "/identities", json={"label": str(i)}).raise_for_status()
    assert status(owner, NATIVE).json() == {"state": "unavailable", "reason": "quota", "key_id": KEY_ID, "version": 0}
    assert register(owner, NATIVE).json()["error"]["code"] == "QUOTA_EXCEEDED"
    owner.post(API + "/auth/logout", json={}).raise_for_status()
    assert register(owner, NATIVE).status_code == 401
