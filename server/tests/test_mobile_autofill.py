from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core import PUBLIC_URL, now
from app.main import app
from app.models import AndroidAutofillBinding, Device, Identity
from app.vault import current_code, totp_settings
from test_extension_credentials import saved_card
from test_platform import API, PASSWORD, account, station
from vault_client import KEY_ID, box, decrypt, enable


ROOT = API + "/mobile/autofill/"
NATIVE = {"package_name": "com.example.shop", "cert_sha256": "a1" * 32}
WEB = {"origin": "https://shop.example"}


def stepped(client):
    client.post(API + "/auth/step-up", json={"password": PASSWORD}).raise_for_status()
    enable(client)


def call(client, operation, target, ident=None):
    body = dict(target)
    if ident:
        body["identity_id"] = ident
    return client.post(ROOT + operation, json=body)


def test_web_exact_origin_and_latest_secret(station):
    ui = account(station, "mobile-web@private.test")
    assert call(ui, "list", WEB).json()["error"]["code"] == "STEP_UP_REQUIRED"
    stepped(ui)
    first, alias = saved_card(ui, "A", password="old")
    other, _ = saved_card(ui, "B", login="second-login", password="second-password")
    saved_card(ui, "No login", login="without-password")
    listing = call(ui, "list", WEB)
    assert listing.headers["Cache-Control"] == "no-store"
    assert [row["id"] for row in listing.json()["items"]] == [first, other]
    assert all(set(row) == {"label", "login", "id", "address"} for row in listing.json()["items"])
    path = API + "/identities/" + first + "/vault"
    new_box = box(first, 2, "new", decrypt(ui.get(path).json()["box"]))
    ui.patch(path, json={"version": 1, "box": new_box}).raise_for_status()
    assert call(ui, "fill", WEB, first).json() == {"login": alias, "address": alias, "box": new_box}
    assert [entry["value"] for entry in decrypt(new_box)] == ["new", "old"]
    for different in ("https://news.shop.example", "https://shop.example:444", "https://shop.example.other"):
        assert call(ui, "fill", {"origin": different}, first).status_code == 404
    for invalid in ("http://shop.example", "https://name@shop.example", "https://shop.example/login"):
        assert call(ui, "list", {"origin": invalid}).status_code == 422
    with station.begin() as db:
        db.get(Identity, other).login_origin = "https://shop.example:444"
    assert call(ui, "fill", WEB, other).status_code == 404
    filled = call(ui, "fill", {"origin": "https://shop.example:444"}, other).json()
    assert "password" not in filled and decrypt(filled["box"])[0]["value"] == "second-password"
    assert call(ui, "fill", {**WEB, **NATIVE}, first).status_code == 422
    assert call(ui, "list", {"package_name": NATIVE["package_name"]}).status_code == 422
    assert call(ui, "list", dict(NATIVE, cert_sha256="A" * 64)).status_code == 422


def test_native_binding_is_exact_explicit_repeatable_and_revocable(station):
    ui = account(station, "mobile-native@private.test")
    stepped(ui)
    ident, _ = saved_card(ui, "Приложение", site="", login="demo-login", password="demo-secret")
    second, _ = saved_card(ui, "Второй", password="another-secret")
    assert call(ui, "list", NATIVE).json() == {"key_id": KEY_ID, "items": []}
    assert call(ui, "fill", NATIVE, ident).status_code == 404
    with ThreadPoolExecutor(2) as pool:
        assert all(res.json() == {"bound": True} for res in pool.map(lambda _: call(ui, "bind", NATIVE, ident), range(2)))
    assert call(ui, "bindings", {}, ident).json() == {"items": [NATIVE]}
    call(ui, "bind", NATIVE, second).raise_for_status()
    assert {row["id"] for row in call(ui, "list", NATIVE).json()["items"]} == {ident, second}
    for different in (dict(NATIVE, package_name="com.example.copy"), dict(NATIVE, cert_sha256="b2"*32)):
        assert call(ui, "list", different).json() == {"key_id": KEY_ID, "items": []}
        assert call(ui, "fill", different, ident).status_code == 404
    assert decrypt(call(ui, "fill", NATIVE, ident).json()["box"])[0]["value"] == "demo-secret"
    assert call(ui, "fill", WEB, ident).status_code == 404
    for _ in range(2):
        assert call(ui, "unbind", NATIVE, ident).json() == {"bound": False}
    assert call(ui, "fill", NATIVE, ident).status_code == 404
    assert call(ui, "bindings", {}, ident).json() == {"items": []}


def test_other_account_disabled_empty_vault_and_retirement(station):
    ui = account(station, "mobile-owner@private.test")
    stranger = account(station, "mobile-other@private.test")
    stepped(ui)
    stepped(stranger)
    ident, alias = saved_card(ui, "Personal", password="demo-secret")
    assert call(ui, "bind", NATIVE, ident).json()["bound"]
    for op in ("fill", "bind", "unbind"):
        assert call(stranger, op, NATIVE, ident).status_code == 404
    assert call(stranger, "bindings", {}, ident).status_code == 404
    assert call(stranger, "list", NATIVE).json() == {"key_id": KEY_ID, "items": []}
    path = API + "/identities/" + ident
    ui.patch(path + "/email-settings", json={"state": "disabled", "version": 1}).raise_for_status()
    assert call(ui, "list", NATIVE).json() == {"key_id": KEY_ID, "items": []}
    assert call(ui, "fill", NATIVE, ident).status_code == 404
    assert call(ui, "bind", NATIVE, ident).status_code == 409
    ui.patch(path + "/email-settings", json={"state": "active", "version": 2}).raise_for_status()
    ui.patch(path + "/vault", json={"version": 1, "box": None}).raise_for_status()
    assert call(ui, "fill", NATIVE, ident).status_code == 404
    ui.request("DELETE", path + "/email-alias", json={"address": alias, "version": 3}).raise_for_status()
    assert call(ui, "bindings", {}, ident).status_code == 404
    with station() as db:
        assert db.get(AndroidAutofillBinding, (ident, NATIVE["package_name"], NATIVE["cert_sha256"])) is None


def test_fresh_android_login_scope_mfa_expiry_and_logout(station):
    email = "mobile-fresh@private.test"
    ui = account(station, email)
    phone = TestClient(app, base_url=PUBLIC_URL, headers={"Origin": PUBLIC_URL, "User-Agent": "Ukrytie-Android/4"})
    settings = {"email": email, "password": PASSWORD}
    phone.headers["X-CSRF-Token"] = phone.post(API + "/auth/login", json=settings).json()["csrf_token"]
    assert call(phone, "list", WEB).json() == {"key_id": None, "items": []}
    assert phone.post(ROOT + "list", json=WEB, headers={"X-CSRF-Token": ""}).status_code == 403
    ident = ui.post(API + "/identities", json={"label": "test"}).json()["id"]
    assert phone.get(API + "/identities/" + ident + "/vault").status_code == 403
    with station.begin() as db:
        db.scalar(select(Device).where(Device.autofill_login_at.is_not(None))).autofill_login_at = now() - 600
    assert call(phone, "list", WEB).json()["error"]["code"] == "STEP_UP_REQUIRED"
    stepped(phone)
    assert call(phone, "list", WEB).status_code == 200
    stepped(ui)
    setup = ui.post(API + "/me/mfa/setup", json={}).json()
    code = current_code(totp_settings(setup["secret"]), now())["code"]
    backups = ui.post(API + "/me/mfa/confirm", json={"token": setup["token"], "code": code}).json()["recovery_codes"]
    assert call(phone, "list", WEB).json()["error"]["code"] == "STEP_UP_REQUIRED"
    assert phone.post(API + "/auth/step-up", json={"password": PASSWORD}).json()["error"]["code"] == "MFA_REQUIRED"
    phone.post(API + "/auth/logout", json={}).raise_for_status()
    challenge = phone.post(API + "/auth/login", json=settings).json()
    assert challenge["mfa_required"] and call(phone, "list", WEB).status_code == 401
    login = phone.post(API + "/auth/login/mfa", json={"token": challenge["token"], "code": backups[0]}).json()
    phone.headers["X-CSRF-Token"] = login["csrf_token"]
    assert call(phone, "list", WEB).status_code == 200
    device_id = next(item["id"] for item in ui.get(API + "/me/sessions").json()["items"] if not item["current"])
    ui.delete(API + "/me/sessions/" + device_id).raise_for_status()
    assert call(phone, "list", WEB).status_code == 401
