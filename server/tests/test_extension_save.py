from concurrent.futures import ThreadPoolExecutor

from app.vault import IdentityVault
from test_extension import pair
from test_extension_credentials import SITE, call, saved_card, unlock
from test_platform import API, PASSWORD, account, station


def options(client, grant, login, origin=SITE):
    return call(client, "save-options", grant, origin, login=login)


def save(client, grant, login, password, origin=SITE, action="create", **selection):
    return call(client, "save", grant, origin, login=login, password=password, action=action, **selection)


def test_create_secret_round_trip_exact_origin_and_retries(station):
    owner = account(station, "save-create@local.test")
    client = pair(owner)
    origin = SITE + ":8443"
    grant = unlock(client, origin).json()["grant"]
    login, secret = " Имя ", ' пароль, "вход" '
    assert options(client, grant, login, origin).json() == {"items": [], "can_create": True}
    assert owner.get(API + "/identities").json()["quota"]["used"] == 0
    result = save(client, grant, login, secret, origin)
    ident = result.json()["id"]
    assert result.json() == {"status": "created", "id": ident} and result.headers["cache-control"] == "no-store"
    expected = {"items": [{"id": ident, "version": 1, "label": "shop.example"}], "can_create": False}
    assert options(client, grant, login, origin).json() == expected
    assert save(client, grant, login, secret, origin).json() == {"status": "unchanged", "id": ident}
    assert save(client, grant, login, "different", origin).json()["error"]["code"] == "CREDENTIAL_EXISTS"
    assert options(client, grant, login.strip(), origin).json() == {"items": [], "can_create": True}
    other_grant = unlock(client, SITE).json()["grant"]
    assert options(client, other_grant, login).json() == {"items": [], "can_create": True}
    assert save(client, other_grant, login, "x", action="update", identity_id=ident, version=1).status_code == 404
    contact = owner.get(API + "/identities/" + ident).json()
    assert contact["login_origin"] == origin and contact["site_host"] == "shop.example"
    assert call(client, "fill", grant, origin, identity_id=ident).json() == {
        "login": login, "password": secret, "address": contact["email_alias"]["address"]}
    with station() as db:
        row = db.get(IdentityVault, ident)
        assert row.version == 1 and secret not in row.contents and login not in row.contents


def test_update_explicit_card_preserves_totp_history_and_concurrent_changes(station):
    owner = account(station, "save-update@local.test")
    assert owner.post(API + "/auth/step-up", json={"password": PASSWORD}).is_success
    a, _ = saved_card(owner, "A", login="work", password="old-a")
    b, _ = saved_card(owner, "B", login="work", password="old-b")
    client = pair(owner)
    grant = unlock(client).json()["grant"]
    assert options(client, grant, "work").json() == {
        "items": [{"id": a, "label": "A", "version": 1}, {"id": b, "label": "B", "version": 1}], "can_create": False}
    target = {"action": "update", "identity_id": b, "version": 1}
    with ThreadPoolExecutor(2) as pool:
        attempts = list(pool.map(lambda value: save(client, grant, "work", value, **target), ["one", "two"]))
    assert sorted(result.status_code for result in attempts) == [200, 409]
    changed = "one" if attempts[0].is_success else "two"
    assert next(r for r in attempts if r.status_code == 409).json()["error"]["code"] == "VERSION_CONFLICT"
    assert save(client, grant, "work", changed, **target).json() == {"id": b, "status": "unchanged"}
    assert save(client, grant, "work", "stale", **target).status_code == 409
    assert call(client, "fill", grant, identity_id=a).json()["password"] == "old-a"
    path = API + "/identities/" + b + "/vault"
    assert owner.get(path).json() == {"version": 2, "username": "work", "password_count": 2, "has_totp": True}
    history = owner.post(path + "/reveal", json={"field": "history"}).json()["items"]
    assert [entry["value"] for entry in history] == [changed, "old-b"]
    assert save(client, grant, "another", "no", **target).status_code == 404


def test_alias_without_vault_existing_quota_and_concurrent_create(station):
    owner = account(station, "save-alias@local.test")
    client = pair(owner)
    grant = unlock(client).json()["grant"]
    bare = owner.post(API + "/identities", json={"label": "Alias", "site_host": "shop.example"}).json()
    alias, ident = bare["email_alias"]["address"], bare["id"]
    assert options(client, grant, alias).json() == {
        "items": [{"id": ident, "label": "Alias", "version": 0}], "can_create": False}
    assert save(client, grant, alias, "first", action="update", identity_id=ident, version=0).json() == {
        "status": "updated", "id": ident}
    assert owner.get(API + "/identities").json()["quota"]["used"] == 1
    with ThreadPoolExecutor(2) as pool:
        raced = list(pool.map(lambda _: save(client, grant, "unique", "race").json(), range(2)))
    assert len({r["id"] for r in raced}) == 1 and sorted(r["status"] for r in raced) == ["created", "unchanged"]
    assert options(client, grant, "later").json()["can_create"]
    assert save(client, grant, "third", "value").is_success
    assert options(client, grant, "later").json() == {"can_create": False, "items": []}
    assert save(client, grant, "later", "no-space").json()["error"]["code"] == "QUOTA_EXCEEDED"
    assert owner.get(API + "/identities").json()["quota"]["used"] == 3


def test_grant_owner_state_validation_and_invalid_input(station):
    owner = account(station, "save-owner@local.test")
    stranger = account(station, "save-stranger@local.test")
    client, other = pair(owner), pair(stranger)
    grant, other_grant = unlock(client).json()["grant"], unlock(other).json()["grant"]
    assert save(other, grant, "x", "pw").status_code == 403
    assert options(client, grant, "x", origin="https://else.example").status_code == 403
    assert save(client, grant, "x", "pw", origin="http://shop.example").status_code == 422
    assert options(client, "", "x").status_code == 403
    assert save(client, grant, "x", "pw", action="update").status_code == 422
    assert save(client, grant, "x", "pw", identity_id="spurious").status_code == 422
    for login, password in [("", "pw"), ("x" * 255, "pw"), ("x", ""), ("x", "x" * 1025), ("x", "\x00")]:
        assert save(client, grant, login, password).status_code == 422
    assert owner.get(API + "/identities").json()["quota"]["used"] == 0
    ident = save(client, grant, "x", "secret").json()["id"]
    target = {"action": "update", "identity_id": ident, "version": 1}
    assert save(other, other_grant, "x", "pw", **target).status_code == 404
    assert owner.patch(API + "/identities/" + ident + "/email-settings", json={"state": "disabled", "version": 1}).is_success
    assert options(client, grant, "x").json()["items"] == []
    assert save(client, grant, "x", "pw", **target).status_code == 404
    assert client.post(API + "/extension/disconnect", json={}).is_success
    assert options(client, grant, "x").status_code == 401
