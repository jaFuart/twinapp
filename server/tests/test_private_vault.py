"""Independent clients, account boundaries and the one-way upgrade."""
import json
import secrets
from uuid import uuid4

import pytest
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from sqlalchemy import select

from app.core import open_seal
from app.models import Identity, User
from app.vault import IdentityVault
from test_extension import pair
from test_extension_credentials import SITE, call, unlock
from test_platform import API, PASSWORD, account, station
from vault_client import KEY, KEY_ID, box, decode, decrypt, enable, encode

PRIVATE = API + "/vault/private/"
MOBILE = API + "/mobile/autofill/"
IMPORT = API + "/imports/chrome/private"


def field(ident, version, kind, value):
    nonce = secrets.token_bytes(12)
    aad = f"twin:v3:{kind}:{KEY_ID}:{ident}:{version}".encode()
    return dict(id=ident, version=version, key_id=KEY_ID, nonce=encode(nonce),
                ciphertext=encode(AESGCM(KEY).encrypt(nonce, value.encode(), aad)))


def read_field(data, kind):
    aad = f"twin:v3:{kind}:{KEY_ID}:{data['id']}:{data['version']}".encode()
    return AESGCM(KEY).decrypt(decode(data["nonce"]), decode(data["ciphertext"]), aad).decode()


def step(owner):
    assert owner.post(API + "/auth/step-up", json={"password": PASSWORD}).status_code == 200


def protect(owner):
    step(owner)
    enable(owner)
    assert owner.post(PRIVATE + "upgrade", json={"key_id": KEY_ID, "items": []}).status_code == 200


def test_atomic_upgrade_and_no_downgrade(station):
    owner = account(station, "upgrade@private.test")
    assert owner.post(PRIVATE + "prepare", json={}).status_code == 403
    step(owner)
    enable(owner)
    assert owner.post(PRIVATE + "index", json={}).status_code == 409
    login, seed, note = "unlisted-guest", "JBSWY3DPEHPK3PXP", "hidden-note"
    def create(label):
        return owner.post(API + "/identities", json={"label": label, "note": note}).json()["id"]
    one, two = create("Книжный"), create("Заказы")
    empty = owner.post(API + "/identities", json={"label": "Пустая"}).json()["id"]
    url = API + "/identities/" + one
    old = {"version": 0, "box": box(one, 1, "password-one"), "username": login, "totp_secret": seed}
    assert owner.patch(url + "/vault", json=old).status_code == 200
    snapshot = owner.post(API + "/me/exports").raise_for_status().json()
    link = API + "/me/exports/" + snapshot["id"]
    prepared = owner.post(PRIVATE + "prepare", json={}).json()
    assert not prepared["ready"] and len(prepared["items"]) == 2
    first = next(x for x in prepared["items"] if x["id"] == one)
    assert first["username"] == login and first["legacy_totp"]["key"] == seed
    info = json.dumps({"note": note, "totp": first["legacy_totp"]})
    both = [dict(id=one, version=1, card_version=1, box=box(one, 2, "password-one"),
                 fields_box=field(one, 2, "fields", info), login_box=field(one, 2, "login", login)),
            dict(id=two, version=0, card_version=1, box=None, login_box=None, fields_box=field(two, 1, "fields", note))]
    def upgrade(rows):
        return owner.post(PRIVATE + "upgrade", json={"items": rows, "key_id": KEY_ID})
    for invalid in [both + [dict(both[1], id=empty)], [dict(both[0], fields_box=None), both[1]],
                    both[:1], both + both[:1], [both[0], {**both[1], "card_version": 2}],
                    [{**both[0], "login_box": None}, both[1]],
                    [{**both[0], "fields_box": both[1]["fields_box"]}, both[1]]]:
        assert upgrade(invalid).status_code == 409
        assert owner.post(PRIVATE + "prepare", json={}).json() == prepared
    assert owner.get(link).status_code == 200
    assert upgrade(both).json() == upgrade(both).json() == {"ready": True}
    assert owner.get(link).status_code == 404
    assert owner.post(API + "/me/exports").raise_for_status().json()["id"] != snapshot["id"]
    assert owner.post(PRIVATE + "prepare", json={}).json()["items"] == []
    assert owner.patch(url + "/vault", json={**old, "version": 2}).status_code == 409
    assert owner.patch(url, json={"note": "old text", "version": 2}).status_code == 409
    assert owner.post(url + "/vault/reveal", json={"field": "code"}).status_code == 404
    view = owner.get(url + "/vault").json()
    assert read_field(view["fields_box"], "fields") == info
    assert read_field(view["login_box"], "login") == login
    assert decrypt(view["box"])[0]["value"] == "password-one"
    with station() as db:
        assert db.get(Identity, one).note == db.get(Identity, two).note == ""
        assert db.scalar(select(User)).private_vault
        stored = db.get(IdentityVault, one)
        inner = open_seal(stored.contents, f"identity-vault:v1:{db.get(Identity, one).user_id}:{one}")
        assert all(v not in inner for v in (login, note, seed, "password-one"))


def test_encrypted_profile_and_scoped_fill(station):
    owner = account(station, "profile@private.test")
    other = account(station, "unrelated@private.test")
    client = pair(owner)
    protect(owner)
    protect(other)
    ident = owner.post(API + "/identities", json={"label": "Site", "site_host": SITE}).json()["id"]
    url = API + "/identities/" + ident + "/private-vault"
    item = {"version": 0, "card_version": 1, "box": box(ident, 1, "secret-pass"),
            "login_box": field(ident, 1, "login", "user-hidden"),
            "fields_box": field(ident, 1, "fields", "private-contents")}
    assert other.patch(url, json=item).status_code == 404
    assert owner.patch(url, json={**item, "username": "plain"}).status_code == 422
    assert owner.patch(url, json={**item, "fields_box": item["login_box"]}).status_code == 422
    assert owner.patch(url, json=item).status_code == 200
    assert owner.patch(url, json=item).status_code == 409
    assert other.post(PRIVATE + "index", json={}).json()["items"] == []
    grant = unlock(client).json()["grant"]
    for result in [call(client, "list", grant).json()["items"][0],
                   call(client, "fill", grant, identity_id=ident).json(),
                   owner.post(MOBILE + "list", json={"origin": SITE}).json()["items"][0],
                   owner.post(MOBILE + "fill", json={"origin": SITE, "identity_id": ident}).json()]:
        assert read_field(result["login_box"], "login") == "user-hidden"
        assert not result["login"] and "fields_box" not in result
    assert call(client, "save-options", grant, login="leaky").status_code == 409
    assert owner.post(MOBILE + "save-options", json={"origin": SITE, "login": "leaky"}).status_code == 409
    assert not call(client, "save-options", grant, origin="https://another.example", local_match=True).is_success
    assert call(client, "save", grant, local_match=True, action="update", identity_id=ident,
                box=box(ident, 2, "new-pass"), version=1).is_success
    view = owner.get(API + f"/identities/{ident}/vault").json()
    assert read_field(view["fields_box"], "fields") == "private-contents"
    assert decrypt(view["box"])[0]["value"] == "new-pass"


@pytest.mark.parametrize("mobile", [False, True])
def test_local_match_protects_creation_against_stale_options(station, mobile):
    owner = account(station, "create@private.test")
    client = pair(owner)
    protect(owner)
    grant = unlock(client).json()["grant"]
    def send(endpoint, **body):
        if mobile:
            return owner.post(MOBILE + endpoint, json={"origin": SITE, "local_match": True, **body})
        return call(client, endpoint, grant, local_match=True, **body)
    snap = send("save-options").json()
    assert snap["items"] == [] and snap["can_create"]
    ident = str(uuid4())
    data = dict(snapshot=snap["snapshot"], box=box(ident, 1, "secret"), action="create")
    assert send("save", **data).status_code == 422
    assert send("save", **data, login_box=field(ident, 1, "login", "the-login")).status_code == 200
    assert send("save", **data).status_code == 409
    with station() as db:
        assert db.scalar(select(User)).private_login_used
    fresh = send("save-options").json()
    assert len(fresh["items"]) == 1 and fresh["snapshot"] != snap["snapshot"]
    assert read_field(fresh["items"][0]["login_box"], "login") == "the-login"


def test_private_import_atomic_and_retry_safe(station):
    owner = account(station, "csv@private.test")
    protect(owner)
    index = owner.post(PRIVATE + "index", json={}).json()
    ident = str(uuid4())
    source = {"row": 1, "origin": SITE, "name": "Shop", "box": box(ident, 1, "pw"),
              "login_box": field(ident, 1, "login", "user")}
    def commit(*rows):
        return owner.post(IMPORT, json={"snapshot": index["snapshot"], "rows": rows})
    assert commit({**source, "username": "leak"}).status_code == 422
    assert commit({**source, "name": "invalid\nname"}).status_code == 422
    assert commit(*[source] * (index["remaining"] + 1)).status_code == 409
    assert commit(source, {**source, "origin": "http://"}).status_code == 422
    assert owner.post(PRIVATE + "index", json={}).json() == index
    assert commit(source).json()["items"][0]["status"] == "created"
    assert commit(source).status_code == 409
    new = owner.post(PRIVATE + "index", json={}).json()
    assert len(new["items"]) == 1 and read_field(new["items"][0]["login_box"], "login") == "user"
    assert owner.post(API + "/imports/chrome/preview", json={"rows": [
        {"row": 1, "origin": SITE, "username": "test"}]}).status_code == 409


def test_change_site_of_password_requires_fresh_authentication(station):
    from app.models import Device

    owner = account(station, "rebind@private.test")
    protect(owner)
    card = owner.post(API + "/identities", json={"label": "Card", "site_host": "old.test"}).json()
    ident = card["id"]
    path = API + "/identities/" + ident
    saved = owner.patch(path + "/private-vault", json={
        "version": 0, "card_version": 1, "box": box(ident, 1, "secret"),
        "login_box": field(ident, 1, "login", "user"), "fields_box": None,
    })
    assert saved.status_code == 200
    with station() as db:
        device = db.scalar(select(Device))
        device.step_up_at = 0
        db.commit()
    assert owner.patch(path, json={"label": "New", "site_host": "old.test", "version": 1}).status_code == 200
    data = {"site_host": "new.test", "version": 2}
    assert owner.patch(path, json=data).json()["error"]["code"] == "STEP_UP_REQUIRED"
    assert owner.get(path).json()["site_host"] == "old.test"
    step(owner)
    assert owner.patch(path, json=data).json()["site_host"] == "new.test"


def test_upgrade_preserves_address_login(station):
    owner = account(station, "alias-upgrade@private.test")
    step(owner)
    enable(owner)
    card = owner.post(API + "/identities", json={"label": "Alias"}).json()
    ident = card["id"]
    path = API + "/identities/" + ident + "/vault"
    old = {"version": 0, "box": box(ident, 1, "secret"), "username": card["email_alias"]["address"]}
    assert owner.patch(path, json=old).status_code == 200
    item = dict(id=ident, version=1, card_version=1, box=box(ident, 2, "secret"),
                fields_box=None, login_box=None)
    data = {"key_id": KEY_ID, "items": [item]}
    assert owner.post(PRIVATE + "upgrade", json=data).status_code == 409
    item["uses_alias"] = True
    assert owner.post(PRIVATE + "upgrade", json=data).status_code == 200
    view = owner.get(path).json()
    assert not view["username"] and view["uses_alias"]
    assert decrypt(view["box"])[0]["value"] == "secret"


def test_first_password_cannot_follow_a_concurrent_change_of_site(station):
    owner = account(station, "first-save@private.test")
    protect(owner)
    card = owner.post(API + "/identities", json={"label": "Card", "site_host": "old.test"}).json()
    ident = card["id"]
    path = API + "/identities/" + ident
    draft = {"version": 0, "box": box(ident, 1, "secret"), "login_box": None, "fields_box": None}
    assert owner.patch(path + "/private-vault", json=draft).status_code == 422
    draft["card_version"] = card["version"]
    update = owner.patch(path, json={"version": card["version"], "site_host": "other.test"}).json()
    assert owner.patch(path + "/private-vault", json=draft).status_code == 409
    assert owner.get(path + "/vault").json()["version"] == 0
    assert owner.patch(path + "/private-vault", json={**draft, "card_version": update["version"]}).status_code == 200


def test_retired_notes_hidden_and_cleaned_on_upgrade(station):
    from app.dataops import export_rows
    from app.core import now
    owner = account(station, "retired@private.test")
    step(owner)
    enable(owner)
    card = owner.post(API + "/identities", json={"label": "Archive"}).json()
    path = API + "/identities/" + card["id"]
    with station.begin() as db:
        item = db.get(Identity, card["id"])
        item.state, item.address, item.note = "tombstoned", None, "retired-private-text"
        owner_id = item.user_id
    assert not owner.get(path).json()["note"]
    with station() as db:
        assert "retired-private-text" not in str(list(export_rows(db, db.get(User, owner_id), now())))
    assert owner.post(PRIVATE + "prepare", json={}).json()["items"] == []
    assert owner.post(PRIVATE + "upgrade", json={"key_id": KEY_ID, "items": []}).status_code == 200
    with station() as db:
        assert not db.get(Identity, card["id"]).note
