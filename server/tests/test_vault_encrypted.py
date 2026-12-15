"""Password confidentiality, account setup, compatibility and transaction boundaries."""
import json
import secrets
from concurrent.futures import ThreadPoolExecutor

import pytest
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.core import MASTER, open_seal, seal, uid
from app.models import Identity
from app.vault import IdentityVault, totp_settings
from test_extension import pair
from test_platform import API, account, station, ticket
from test_vault import card, unlock
from vault_client import KEY, KEY_ID, aad, box, decode, decrypt, enable, encode, encrypt


SETUP = API + "/vault/key"
LEGACY = SETUP + "/legacy"


def old_vault(station, ident, entries):
    with station.begin() as db:
        contact = db.get(Identity, ident)
        contact.site_host = "old.example"
        data = {"username": "original", "passwords": entries, "totp": totp_settings("JBSWY3DPEHPK3PXP")}
        protected = seal(json.dumps(data), f"identity-vault:v1:{contact.user_id}:{ident}")
        db.add(IdentityVault(identity_id=ident, contents=protected, version=7))


def test_explicit_atomic_migration_includes_disabled_and_keeps_totp(station):
    owner = account(station, "migrate@private.test")
    other = account(station, "other@private.test")
    cards = [card(owner) for _ in range(3)]
    for index, (contact, path) in enumerate(cards):
        entries = [{"value": f"private-{index}-{i}", "set_at": 100 - i} for i in range(3)] if index < 2 else []
        old_vault(station, contact["id"], entries)
    owner.patch(cards[1][1].removesuffix("/vault") + "/email-settings",
                json={"state": "disabled", "version": 1}).raise_for_status()
    assert owner.get(SETUP).status_code == owner.post(LEGACY, json={}).status_code == 403
    unlock(owner)
    unlock(other)
    assert owner.get(SETUP).json() == {"key_id": None, "legacy_count": 2}
    preview = owner.post(API + "/imports/chrome/preview", json={
        "rows": [{"row": 1, "origin": "https://old.example", "username": "original"}]})
    assert preview.json()["items"][0]["status"] == "duplicate_existing" and "private-" not in preview.text
    assert other.post(LEGACY, json={}).json() == {"legacy": []}
    assert owner.post(LEGACY, json={}, headers={"X-CSRF-Token": ""}).status_code == 403
    assert owner.get(cards[0][1]).status_code == 409
    assert owner.post(cards[0][1] + "/reveal", json={"field": "history"}).status_code == 422
    legacy = owner.post(LEGACY, json={}).json()["legacy"]
    items = [{"id": item["id"], "version": item["version"],
              "box": encrypt(item["id"], 8, item["passwords"])} for item in legacy]
    for bad in ([], items[:1], [items[0], items[0]], [items[0], dict(items[1], version=6)],
                [items[0], dict(items[1], box=dict(items[1]["box"], count=1))]):
        result = owner.post(SETUP, json={"key_id": KEY_ID, "items": bad})
        assert result.status_code in (409, 422)
        assert owner.post(LEGACY, json={}).json()["legacy"] == legacy

    request = {"key_id": KEY_ID, "items": items}
    assert owner.post(SETUP, json=request, headers={"X-CSRF-Token": ""}).status_code == 403
    assert owner.post(SETUP, json=request).json() == {"key_id": KEY_ID}
    assert owner.post(SETUP, json=request).json() == {"key_id": KEY_ID}
    assert owner.post(LEGACY, json={}).status_code == 409
    assert owner.get(SETUP).json() == {"key_id": KEY_ID, "legacy_count": 0}
    for source in legacy:
        path = API + "/identities/" + source["id"] + "/vault"
        info = owner.get(path).json()
        assert info["version"] == 8 and info["username"] == "original" and info["has_totp"]
        assert owner.post(path + "/reveal", json={"field": "code"}).is_success
        assert decrypt(info["box"]) == source["passwords"]
        with station() as db:
            row = db.get(IdentityVault, source["id"])
            account_id = db.get(Identity, source["id"]).user_id
            # Even with the service's full envelope key, only the ciphertext is recovered.
            clear = open_seal(row.contents, f"identity-vault:v1:{account_id}:{row.identity_id}")
            assert "private-" not in clear and "passwords" not in clear and encode(KEY) not in clear
            envelope = json.loads(clear)["box"]
            with pytest.raises(InvalidTag):
                AESGCM(MASTER).decrypt(decode(envelope["nonce"]), decode(envelope["ciphertext"]), aad(envelope))
    assert owner.get(cards[2][1]).json()["version"] == 7


def test_account_password_reset_cannot_reset_or_recover_vault(station):
    email = "reset-vault@private.test"
    owner = account(station, email)
    contact, path = card(owner)
    unlock(owner)
    enable(owner)
    site_password = secrets.token_urlsafe(24)
    original = box(contact["id"], 1, site_password)
    owner.patch(path, json={"version": 0, "box": original}).raise_for_status()

    owner.post(API + "/auth/password-reset/request", json={"email": email}).raise_for_status()
    replacement = secrets.token_urlsafe(24)
    owner.post(API + "/auth/password-reset/confirm", json={
        "token": ticket(station, email, "reset"), "password": replacement}).raise_for_status()
    assert owner.get(path).status_code == 401
    session = owner.post(API + "/auth/login", json={"email": email, "password": replacement})
    owner.headers["X-CSRF-Token"] = session.raise_for_status().json()["csrf_token"]
    owner.post(API + "/auth/step-up", json={"password": replacement}).raise_for_status()
    assert owner.get(SETUP).json() == {"key_id": KEY_ID, "legacy_count": 0}
    assert owner.post(LEGACY, json={}).status_code == 409
    assert owner.post(SETUP, json={"key_id": encode(secrets.token_bytes(32)), "items": []}).status_code == 409
    response = owner.get(path).raise_for_status()
    assert site_password not in response.text and encode(KEY) not in response.text
    assert response.json()["box"] == original
    assert decrypt(response.json()["box"])[0]["value"] == site_password


def test_setup_race_and_box_binding(station):
    owner = account(station, "key-owner@private.test")
    contact, path = card(owner)
    unlock(owner)
    current = box(contact["id"], 1, "test-site-secret")
    assert owner.patch(path, json={"version": 0, "box": current}).status_code == 409
    keys = [KEY_ID, encode(secrets.token_bytes(32))]
    with ThreadPoolExecutor(2) as pool:
        replies = list(pool.map(lambda key: owner.post(SETUP, json={"key_id": key, "items": []}), keys))
    assert sorted(response.status_code for response in replies) == [200, 409]
    accepted = owner.get(SETUP).json()["key_id"]
    assert accepted == keys[next(i for i, response in enumerate(replies) if response.status_code == 200)]
    wrong = next(key for key in keys if key != accepted)
    current = dict(current, key_id=accepted)
    for bad in [dict(current, id=uid()), dict(current, version=2), dict(current, key_id=wrong)]:
        assert owner.patch(path, json={"version": 0, "box": bad}).status_code == 409
    for bad in [dict(current, nonce="wrong"), dict(current, count=0), dict(current, count=6),
                dict(current, version=True), dict(current, ciphertext="a" * 25), dict(current, ciphertext="x"*50000)]:
        assert owner.patch(path, json={"version": 0, "box": bad}).status_code == 422
    assert owner.get(path).json()["version"] == 0


def test_every_password_endpoint_rejects_plaintext_and_mixed_requests(station):
    owner = account(station, "mixed@private.test")
    unlock(owner)
    enable(owner)
    contact, path = card(owner)
    ciphertext = box(contact["id"], 1, "password-on-client")
    browser = pair(owner)
    ext = API + "/extension/credentials/"
    mobile = API + "/mobile/autofill/"
    target = {"origin": "https://shop.example"}
    for extras in ({}, {"box": ciphertext}):
        raw = dict(extras, password="DO-NOT-REFLECT")
        responses = [
            owner.patch(path, json=dict(raw, version=0)),
            owner.post(API + "/imports/chrome/commit", json={"rows": [dict(raw, **target, row=2, username="user")]}),
        ]
        for client, endpoint in [(browser, ext), (owner, mobile)]:
            responses.append(client.post(endpoint + "registration", json=dict(raw, **target)))
            responses.append(client.post(endpoint + "save", json=dict(raw, **target, login="user", action="create")))
        for result in responses:
            assert result.status_code == 422 and "DO-NOT-REFLECT" not in result.text
    assert owner.get(path).json()["version"] == 0
    assert owner.patch(path, json={"version": 0, "box": ciphertext}).is_success
    assert owner.patch(path, json={"version": 1, "username": "unexpected"}).status_code == 409
    assert owner.get(path).json()["box"] == ciphertext
    with station.begin() as db:
        db.get(IdentityVault, contact["id"]).version += 1
    assert owner.get(path).json()["error"]["code"] == "VAULT_DAMAGED"


def test_client_uuid_collision_cannot_replace_existing_card(station):
    owner = account(station, "import@private.test")
    other = account(station, "foreign@private.test")
    unlock(owner)
    enable(owner)
    foreign, _ = card(other)
    existing = box(foreign["id"], 1, "other-owner")
    batch = {"rows": [{"origin": "https://shop.example", "row": 1, "username": "user", "box": existing}]}
    result = owner.post(API + "/imports/chrome/commit", json=batch)
    assert result.status_code == 409 and foreign["id"] not in result.text
    assert owner.get(API + "/identities").json()["quota"]["used"] == 0
    assert other.get(API + "/identities/" + foreign["id"]).json() == foreign
