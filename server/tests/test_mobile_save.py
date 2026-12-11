from concurrent.futures import ThreadPoolExecutor

from app.models import Identity
from app.vault import IdentityVault, vault_contents
from test_extension_credentials import saved_card
from test_mobile_autofill import NATIVE, WEB, call, stepped
from test_platform import API, account, station


def test_native_save_creates_and_binds_once_then_detects_conflicting_update(station):
    owner = account(station, "save-native@private.test")
    stepped(owner)
    target = {**NATIVE, "login": "login@native.test"}
    assert call(owner, "save-options", target).json() == {"items": [], "can_create": True}
    create = {**target, "action": "create", "password": "first-pass", "app_label": "Магазин"}
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda _: call(owner, "save", create).json(), range(2)))
    assert sorted(result["status"] for result in results) == ["created", "unchanged"]
    ident = results[0]["id"]
    assert results[1]["id"] == ident
    assert owner.get(API + "/identities").json()["quota"]["used"] == 1
    assert call(owner, "bindings", {}, ident).json() == {"items": [NATIVE]}
    listing = call(owner, "save-options", target)
    filled = call(owner, "fill", NATIVE, ident).json()
    assert listing.json() == {"can_create": False, "items": [
        {"id": ident, "label": "Магазин", "version": 1, "address": filled["address"]}]}
    assert listing.headers["Cache-Control"] == "no-store"
    assert filled["password"] == "first-pass"
    assert call(owner, "fill", WEB, ident).status_code == 404
    update = {**target, "action": "update", "identity_id": ident, "version": 1}
    passwords = ["second-pass", "another-pass"]
    with ThreadPoolExecutor(2) as pool:
        changes = list(pool.map(lambda value: call(owner, "save", {**update, "password": value}), passwords))
    assert sorted(result.status_code for result in changes) == [200, 409]
    latest = passwords[next(i for i, result in enumerate(changes) if result.status_code == 200)]
    assert call(owner, "save", dict(update, password=latest)).json() == {"id": ident, "status": "unchanged"}
    assert call(owner, "fill", NATIVE, ident).json()["password"] == latest
    with station() as db:
        row = db.get(IdentityVault, ident)
        assert row.version == 2 and latest not in row.contents


def test_web_save_checks_origin_login_owner_and_vault_version(station):
    owner = account(station, "save-mobile-web@private.test")
    other = account(station, "save-mobile-web-other@private.test")
    stepped(owner)
    stepped(other)
    target = {"origin": WEB["origin"] + ":8443"}
    login = {**target, "login": "Existing"}
    original = " pw with spaces "
    ident = call(owner, "save", dict(login, action="create", password=original)).json()["id"]
    edit = {"login": "Existing", "action": "update", "password": "replacement", "version": 1}
    for wrong in [WEB, {"origin": "https://sub.shop.example:8443"}, NATIVE]:
        assert call(owner, "save", {**wrong, **edit}, ident).status_code == 404
    assert call(other, "save", {**target, **edit}, ident).status_code == 404
    assert call(owner, "save", {**target, **edit, "login": "existing"}, ident).status_code == 404
    assert call(owner, "save", {**login, "action": "create", "password": "different"}).status_code == 409
    vault_path = API + "/identities/" + ident + "/vault"
    owner.patch(vault_path, json={"version": 1, "password": "cabinet-change"}).raise_for_status()
    assert call(owner, "save", {**target, **edit}, ident).json()["error"]["code"] == "VERSION_CONFLICT"
    assert call(owner, "fill", target, ident).json()["password"] == "cabinet-change"
    assert call(owner, "save", {**target, **edit, "version": 2}, ident).json() == {"id": ident, "status": "updated"}
    with station() as db:
        row = db.get(IdentityVault, ident)
        data, _ = vault_contents(row, db.get(Identity, ident).user_id, ident)
        assert [p["value"] for p in data["passwords"]] == ["replacement", "cabinet-change", original]


def test_native_save_requires_explicit_card_if_logins_collide_and_rechecks_binding(station):
    owner = account(station, "save-native-choice@private.test")
    stepped(owner)
    first, first_address = saved_card(owner, "Магазин", site="", login="same", password="old")
    second, second_address = saved_card(owner, "Магазин", site="", login="same", password="old")
    for ident in (first, second):
        call(owner, "bind", NATIVE, ident).raise_for_status()
    target = {**NATIVE, "login": "same"}
    options = call(owner, "save-options", target).json()["items"]
    assert first_address != second_address
    assert {(row["id"], row["label"], row["address"]) for row in options} == {
        (first, "Магазин", first_address), (second, "Магазин", second_address)}
    assert call(owner, "save", dict(target, action="create", password="old")).status_code == 409
    selection = {**target, "action": "update", "version": 1, "password": "selected"}
    call(owner, "save", selection, second).raise_for_status()
    assert call(owner, "fill", NATIVE, first).json()["password"] == "old"
    assert call(owner, "fill", NATIVE, second).json()["password"] == "selected"
    call(owner, "unbind", NATIVE, second).raise_for_status()
    assert call(owner, "save", dict(selection, version=2), second).status_code == 404
    assert call(owner, "save", dict(selection, cert_sha256="b3"*32), first).status_code == 404


def test_save_auth_csrf_quota_and_invalid_target(station):
    owner = account(station, "save-mobile-validation@private.test")
    login = {**NATIVE, "login": "u"}
    create = {**login, "action": "create", "password": "private"}
    assert call(owner, "save", create).json()["error"]["code"] == "STEP_UP_REQUIRED"
    stepped(owner)
    csrf = owner.headers.pop("X-CSRF-Token")
    assert call(owner, "save", create).status_code == 403
    owner.headers["X-CSRF-Token"] = csrf
    for fields in [dict(create, app_label=" \n"), dict(create, app_label="Ошибка\u202e"),
                   dict(create, app_label="a"*81), dict(create, **WEB),
                   dict(create, identity_id="spurious"), dict(create, login=""),
                   dict(create, version=0), dict(create, password="\x00")]:
        assert call(owner, "save", fields).status_code == 422
    assert call(owner, "save-options", dict(login, password="private")).status_code == 422
    assert owner.get(API + "/identities").json()["quota"]["used"] == 0
    for suffix in ["1", "2", "3"]:
        call(owner, "save", dict(create, login=suffix)).raise_for_status()
    assert call(owner, "save-options", login).json() == {"items": [], "can_create": False}
    assert call(owner, "save", create).json()["error"]["code"] == "QUOTA_EXCEEDED"
    owner.post(API + "/auth/logout", json={}).raise_for_status()
    assert call(owner, "save", create).status_code == 401
