from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

from app.vault import IdentityVault
from test_extension import pair
from test_extension_credentials import SITE, call, saved_card, unlock
from test_platform import API, PASSWORD, account, station
from vault_client import KEY_ID, box, decrypt, enable


def options(client, grant, login, origin=SITE):
    return call(client, "save-options", grant, origin, login=login)


def save(client, grant, login, encrypted, origin=SITE, action="create", **selection):
    return call(client, "save", grant, origin, login=login, box=encrypted, action=action, **selection)


def pair_vault(owner):
    owner.post(API + "/auth/step-up", json={"password": PASSWORD}).raise_for_status()
    enable(owner)
    return pair(owner)


def test_create_secret_round_trip_exact_origin_and_retries(station):
    owner = account(station, "save-create@local.test")
    client = pair_vault(owner)
    origin = SITE + ":8443"
    grant = unlock(client, origin).json()["grant"]
    login, secret = " Имя ", ' пароль, "вход" '
    empty = {"items": [], "can_create": True, "key_id": KEY_ID}
    assert options(client, grant, login, origin).json() == empty
    assert owner.get(API + "/identities").json()["quota"]["used"] == 0
    ident = str(uuid4())
    encrypted = box(ident, 1, secret)
    result = save(client, grant, login, encrypted, origin)
    assert result.json() == {"status": "created", "id": ident} and result.headers["cache-control"] == "no-store"
    expected = {"items": [{"id": ident, "version": 1, "label": "shop.example", "box": encrypted}],
                "can_create": False, "key_id": KEY_ID}
    assert options(client, grant, login, origin).json() == expected
    assert save(client, grant, login, encrypted, origin).json() == {"status": "unchanged", "id": ident}
    different = box(str(uuid4()), 1, "different")
    assert save(client, grant, login, different, origin).json()["error"]["code"] == "CREDENTIAL_EXISTS"
    assert options(client, grant, login.strip(), origin).json() == empty
    other_grant = unlock(client, SITE).json()["grant"]
    assert options(client, other_grant, login).json() == empty
    assert save(client, other_grant, login, box(ident, 2, "x"), action="update", identity_id=ident, version=1).status_code == 404
    contact = owner.get(API + "/identities/" + ident).json()
    assert contact["login_origin"] == origin and contact["site_host"] == "shop.example"
    filled = call(client, "fill", grant, origin, identity_id=ident).json()
    assert filled == {"login": login, "box": encrypted, "address": contact["email_alias"]["address"]}
    assert decrypt(filled["box"])[0]["value"] == secret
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
    records = options(client, grant, "work").json()
    assert records["key_id"] == KEY_ID and not records["can_create"]
    assert [(item["id"], item["label"], item["version"]) for item in records["items"]] == [(a, "A", 1), (b, "B", 1)]
    history = decrypt(records["items"][1]["box"])
    target = {"action": "update", "identity_id": b, "version": 1}
    writes = [box(b, 2, value, history) for value in ("one", "two")]
    with ThreadPoolExecutor(2) as pool:
        attempts = list(pool.map(lambda value: save(client, grant, "work", value, **target), writes))
    assert sorted(result.status_code for result in attempts) == [200, 409]
    chosen = writes[0] if attempts[0].is_success else writes[1]
    changed = "one" if attempts[0].is_success else "two"
    assert next(r for r in attempts if r.status_code == 409).json()["error"]["code"] == "VERSION_CONFLICT"
    assert save(client, grant, "work", chosen, **target).json() == {"id": b, "status": "unchanged"}
    assert save(client, grant, "work", box(b, 2, "stale"), **target).status_code == 409
    assert decrypt(call(client, "fill", grant, identity_id=a).json()["box"])[0]["value"] == "old-a"
    path = API + "/identities/" + b + "/vault"
    summary = owner.get(path).json()
    assert summary == {"version": 2, "username": "work", "password_count": 2, "has_totp": True, "box": chosen}
    assert owner.post(path + "/reveal", json={"field": "history"}).status_code == 422
    assert [entry["value"] for entry in decrypt(summary["box"])] == [changed, "old-b"]
    assert save(client, grant, "another", box(b, 2, "no"), **target).status_code == 404


def test_alias_without_vault_existing_quota_and_concurrent_create(station):
    owner = account(station, "save-alias@local.test")
    client = pair_vault(owner)
    grant = unlock(client).json()["grant"]
    bare = owner.post(API + "/identities", json={"label": "Alias", "site_host": "shop.example"}).json()
    alias, ident = bare["email_alias"]["address"], bare["id"]
    assert options(client, grant, alias).json() == {
        "items": [{"id": ident, "label": "Alias", "version": 0, "box": None}], "can_create": False, "key_id": KEY_ID}
    assert save(client, grant, alias, box(ident, 1, "first"), action="update", identity_id=ident, version=0).json() == {
        "status": "updated", "id": ident}
    assert owner.get(API + "/identities").json()["quota"]["used"] == 1
    encrypted = box(str(uuid4()), 1, "race")
    with ThreadPoolExecutor(2) as pool:
        raced = list(pool.map(lambda _: save(client, grant, "unique", encrypted).json(), range(2)))
    assert len({r["id"] for r in raced}) == 1 and sorted(r["status"] for r in raced) == ["created", "unchanged"]
    assert options(client, grant, "later").json()["can_create"]
    assert save(client, grant, "third", box(str(uuid4()), 1, "value")).is_success
    assert options(client, grant, "later").json() == {"can_create": False, "items": [], "key_id": KEY_ID}
    assert save(client, grant, "later", box(str(uuid4()), 1, "no-space")).json()["error"]["code"] == "QUOTA_EXCEEDED"
    assert owner.get(API + "/identities").json()["quota"]["used"] == 3


def test_grant_owner_state_validation_and_invalid_input(station):
    owner = account(station, "save-owner@local.test")
    stranger = account(station, "save-stranger@local.test")
    client, other = pair_vault(owner), pair_vault(stranger)
    grant, other_grant = unlock(client).json()["grant"], unlock(other).json()["grant"]
    encrypted = box(str(uuid4()), 1, "synthetic")
    assert save(other, grant, "x", encrypted).status_code == 403
    assert options(client, grant, "x", origin="https://else.example").status_code == 403
    assert save(client, grant, "x", encrypted, origin="http://shop.example").status_code == 422
    assert options(client, "", "x").status_code == 403
    assert save(client, grant, "x", encrypted, action="update").status_code == 422
    assert save(client, grant, "x", encrypted, identity_id="spurious").status_code == 422
    for login in ("", "x" * 255, "x\x00"):
        assert save(client, grant, login, encrypted).status_code == 422
    for invalid in ("", "x" * 255, None, {**encrypted, "ciphertext": "x"}):
        assert save(client, grant, "x", invalid).status_code == 422
    assert call(client, "save", grant, login="x", password="plain", action="create", box=encrypted).status_code == 422
    assert owner.get(API + "/identities").json()["quota"]["used"] == 0
    ident = save(client, grant, "x", encrypted).json()["id"]
    target = {"action": "update", "identity_id": ident, "version": 1}
    assert save(other, other_grant, "x", encrypted, **target).status_code == 404
    assert owner.patch(API + "/identities/" + ident + "/email-settings", json={"state": "disabled", "version": 1}).is_success
    assert options(client, grant, "x").json()["items"] == []
    assert save(client, grant, "x", encrypted, **target).status_code == 404
    assert client.post(API + "/extension/disconnect", json={}).is_success
    assert options(client, grant, "x").status_code == 401
