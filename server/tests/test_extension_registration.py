from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

from sqlalchemy import func, select

from app import extension_credentials
from app.core import fail
from app.models import Identity, Tombstone
from app.vault import IdentityVault
from test_extension import pair, site
from test_extension_credentials import SITE, call, saved_card, unlock
from test_platform import API, PASSWORD, account, station
from vault_client import KEY_ID, box, decrypt, enable


SECRET = "Generated-test-password-1"
OTHER = "Generated-test-password-2"


def register(client, grant, password=SECRET, origin=SITE, *, envelope=None, **expected):
    if envelope is None:
        envelope = box(str(uuid4()), 1, password)
    return call(client, "registration", grant, origin, box=envelope, **expected)


def enable_vault(owner):
    owner.post(API + "/auth/step-up", json={"password": PASSWORD}).raise_for_status()
    enable(owner)


def status(client, grant, origin=SITE):
    return call(client, "registration-status", grant, origin)


def test_atomic_new_alias_retried_and_filled_on_exact_origin(station):
    owner = account(station, "generate-new@local.test")
    enable_vault(owner)
    client = pair(owner)
    origin = SITE + ":8443"
    grant = unlock(client, origin).json()["grant"]
    assert status(client, grant, origin).json() == {"state": "new", "key_id": KEY_ID, "version": 0}
    assert owner.get(API + "/identities").json()["quota"]["used"] == 0
    encrypted = box(str(uuid4()), 1, SECRET)
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda _: register(client, grant, origin=origin, envelope=encrypted).json(), [1, 2]))
    assert sorted(result["status"] for result in results) == ["created", "unchanged"]
    ident, address = results[0]["id"], results[0]["address"]
    assert all(result["id"] == ident and result["address"] == address for result in results)
    assert ident == encrypted["id"]
    assert status(client, grant, origin).json() == {
        "state": "saved", "id": ident, "address": address, "key_id": KEY_ID, "version": 1, "box": encrypted}
    assert register(client, grant, OTHER, origin, expected_id=ident).json()["error"]["code"] == "REGISTRATION_CHANGED"
    assert register(client, grant, SECRET, origin, expected_id="other").status_code == 409
    assert site(client, "lookup", origin).json()["address"] == address
    filled = call(client, "fill", grant, origin, identity_id=ident).json()
    assert filled == {"login": address, "address": address, "box": encrypted}
    assert decrypt(filled["box"])[0]["value"] == SECRET
    assert register(client, grant, origin=SITE).status_code == 403
    other_grant = unlock(client).json()["grant"]
    assert status(client, other_grant).json() == {"state": "new", "key_id": KEY_ID, "version": 0}
    assert call(client, "fill", other_grant, identity_id=ident).status_code == 404
    assert owner.get(API + "/identities").json()["quota"] == {"used": 1, "limit": 3}
    with station() as db:
        row = db.get(IdentityVault, ident)
        assert row.version == 1 and SECRET not in row.contents


def test_existing_alias_readonly_preview_respects_selection_quota_and_totp(station):
    owner = account(station, "generate-existing@local.test")
    owner.post(API + "/auth/step-up", json={"password": PASSWORD}).raise_for_status()
    ident, address = saved_card(owner, "Магазин")
    for label in ["other", "third"]:
        owner.post(API + "/identities", json={"label": label}).raise_for_status()
    client = pair(owner)
    grant = unlock(client).json()["grant"]
    assert status(client, grant).json() == {
        "state": "empty", "id": ident, "address": address, "key_id": KEY_ID, "version": 1}
    with station() as db:
        assert db.get(Identity, ident).extension_site is None
    assert register(client, grant).json()["error"]["code"] == "REGISTRATION_CHANGED"
    encrypted = box(ident, 2, SECRET)
    assert register(client, grant, expected_id=ident, envelope=encrypted).json() == {
        "status": "saved", "id": ident, "address": address}
    assert site(client, "create", SITE).json()["address"] == address
    assert owner.get(API + "/identities/" + ident + "/vault").json() == {
        "username": address, "version": 2, "password_count": 1, "has_totp": True, "box": encrypted}
    full_site = "https://full.example"
    full_grant = unlock(client, full_site).json()["grant"]
    assert status(client, full_grant, full_site).json() == {
        "state": "unavailable", "reason": "quota", "key_id": KEY_ID, "version": 0}
    assert register(client, full_grant, origin=full_site).json()["error"]["code"] == "QUOTA_EXCEEDED"
    with station() as db:
        card = db.get(Identity, ident)
        assert card.login_origin == card.extension_site == SITE


def test_conflicting_card_never_receives_generated_password(station):
    owner = account(station, "generate-conflict@local.test")
    owner.post(API + "/auth/step-up", json={"password": PASSWORD}).raise_for_status()
    ident, address = saved_card(owner, "Ручной вход", login="somebody")
    client, other_client = pair(owner), pair(owner)
    grant = unlock(client).json()["grant"]
    assert status(other_client, grant).status_code == 403 and register(other_client, grant).status_code == 403
    unavailable = {"state": "unavailable", "key_id": KEY_ID, "version": 0}
    assert status(client, grant).json() == {**unavailable, "reason": "different_login"}
    assert register(client, grant, expected_id=ident).json()["error"]["code"] == "REGISTRATION_UNAVAILABLE"
    assert owner.get(API + "/identities/" + ident + "/vault").json()["password_count"] == 0
    other, _ = saved_card(owner, "Второй", password="old password")
    assert status(client, grant).json() == {**unavailable, "reason": "ambiguous"}
    assert register(client, grant).json()["error"]["code"] == "REGISTRATION_UNAVAILABLE"
    imported_origin = SITE + ":8443"
    with station.begin() as db:
        db.get(Identity, other).login_origin = imported_origin
    port_grant = unlock(client, imported_origin).json()["grant"]
    assert status(client, port_grant, imported_origin).json() == {**unavailable, "reason": "different_login"}
    assert status(client, grant).json() == {**unavailable, "reason": "different_login"}
    current = owner.get(API + "/identities/" + ident).json()
    owner.patch(API + "/identities/" + ident + "/email-settings", json={
        "state": "disabled", "version": current["version"]}).raise_for_status()
    assert status(client, grant).json() == {**unavailable, "reason": "inactive"}
    current = owner.get(API + "/identities/" + ident).json()
    owner.request("DELETE", API + "/identities/" + ident + "/email-alias",
                  json={"version": current["version"], "address": address}).raise_for_status()
    assert status(client, grant).json() == {**unavailable, "reason": "inactive"}


def test_generated_credential_validation_and_atomic_rollback(station, monkeypatch):
    owner = account(station, "generate-retry@local.test")
    enable_vault(owner)
    client = pair(owner)
    grant = unlock(client).json()["grant"]
    assert call(client, "registration", grant, password=SECRET).status_code == 422
    encrypted = box(str(uuid4()), 1, SECRET)
    for invalid in ({"nonce": ""}, {"ciphertext": "x" * 15}, {"count": 2}, {"id": "not-a-card"}):
        assert register(client, grant, envelope={**encrypted, **invalid}).status_code == 422
    assert register(client, grant, expected_id="stale").status_code == 409
    store = extension_credentials.store_vault

    def reject(*args):
        fail(503, "TEST_FAILURE", "Временная ошибка сохранения")

    monkeypatch.setattr(extension_credentials, "store_vault", reject)
    assert register(client, grant).status_code == 503
    assert owner.get(API + "/identities").json()["quota"]["used"] == 0
    with station() as db:
        assert db.scalar(select(func.count()).select_from(Tombstone)) == 0
        assert db.scalar(select(func.count()).select_from(IdentityVault)) == 0
    monkeypatch.setattr(extension_credentials, "store_vault", store)
    assert register(client, grant).json()["status"] == "created"


def test_email_created_in_form_is_the_same_card_and_stale_preview_cannot_overwrite(station):
    owner = account(station, "generate-inline@local.test")
    enable_vault(owner)
    client = pair(owner)
    grant = unlock(client).json()["grant"]
    assert status(client, grant).json() == {"state": "new", "key_id": KEY_ID, "version": 0}
    address = site(client, "create", SITE).json()["address"]
    target = status(client, grant).json()
    assert target["state"] == "empty" and target["address"] == address
    ident = target["id"]
    assert register(client, grant).json()["error"]["code"] == "REGISTRATION_CHANGED"
    path = API + "/identities/" + ident + "/vault"
    owner.patch(path, json={"version": 0, "username": "different", "box": box(ident, 1, OTHER)}).raise_for_status()
    assert register(client, grant, expected_id=ident).json()["error"]["code"] == "REGISTRATION_UNAVAILABLE"
    assert owner.post(path + "/reveal", json={"field": "password"}).status_code == 422
    assert decrypt(owner.get(path).json()["box"])[0]["value"] == OTHER
    owner.patch(path, json={"version": 1, "box": None, "username": ""}).raise_for_status()
    assert register(client, grant, expected_id=ident, envelope=box(ident, 3, SECRET)).json() == {
        "status": "saved", "id": ident, "address": address}
    assert owner.get(API + "/identities").json()["quota"]["used"] == 1
