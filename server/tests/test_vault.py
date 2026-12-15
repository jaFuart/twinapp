import base64
import json
from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import select

from app.core import now
from app.dataops import export_rows
from app.models import Device, Identity, User
from app.vault import IdentityVault, current_code, totp_settings
from test_platform import API, PASSWORD, account, station
from vault_client import box, decrypt, enable


def unlock(browser):
    assert browser.post(API + "/auth/step-up", json={"password": PASSWORD}).status_code == 200


def card(browser):
    row = browser.post(API + "/identities", json={"label": "Книжный магазин"}).json()
    return row, API + "/identities/" + row["id"] + "/vault"


def test_vault_authorization_history_and_ciphertext(station):
    owner = account(station, "vault@home.test")
    other = account(station, "outsider@home.test")
    contact, path = card(owner)
    assert owner.get(path).status_code == 403
    unlock(owner)
    unlock(other)
    enable(owner)
    assert owner.get(path).json() == {"version": 0, "username": "", "password_count": 0, "has_totp": False, "box": None}
    assert other.get(path).status_code == 404
    assert other.patch(path, json={"version": 0, "username": "other"}).status_code == 404
    secret = "JBSWY3DPEHPK3PXP"
    first = box(contact["id"], 1, "test-website-secret-1")
    credentials = {"username": "test-private-login", "box": first, "totp_secret": secret}
    assert owner.patch(path, headers={"X-CSRF-Token": ""}, json={"version": 0, **credentials}).status_code == 403
    result = owner.patch(path, json={"version": 0, **credentials})
    assert result.status_code == 200 and result.json()["version"] == 1
    assert result.headers["cache-control"] == "no-store"
    assert "test-website-secret-" not in result.text and secret not in result.text
    for i in range(2, 8):
        current = box(contact["id"], i, f"test-website-secret-{i}", decrypt(result.json()["box"]))
        result = owner.patch(path, json={"version": i - 1, "box": current})
        assert result.status_code == 200 and result.json()["version"] == i
    result = owner.patch(path, json={"version": 7, "box": current})
    assert result.json()["version"] == 7
    path_reveal = path + "/reveal"
    assert other.get(path).status_code == 404
    assert owner.post(path_reveal, headers={"X-CSRF-Token": ""}, json={"field": "password"}).status_code == 403
    assert owner.post(path_reveal, json={"field": "password"}).status_code == 422
    assert owner.post(path_reveal, json={"field": "history"}).status_code == 422
    history = decrypt(owner.get(path).json()["box"])
    assert [entry["value"] for entry in history] == [f"test-website-secret-{i}" for i in range(7, 2, -1)]
    code = owner.post(path_reveal, json={"field": "code"}).json()
    assert len(code["code"]) == 6 and 1 <= code["valid_for"] <= 30
    assert other.post(path_reveal, json={"field": "code"}).status_code == 404
    with station.begin() as db:
        row = db.get(IdentityVault, contact["id"])
        user = db.get(User, db.get(Identity, contact["id"]).user_id)
        assert row.contents.startswith("v1.")
        export = json.dumps(list(export_rows(db, user, now())))
        for value in (credentials["username"], "test-website-secret-", secret):
            assert value not in row.contents and value not in export
        db.scalar(select(Device).where(Device.user_id == user.id)).step_up_at = 0
    listing = owner.get(API + "/identities").text
    assert all(value not in listing for value in (credentials["username"], secret, first["ciphertext"], current["ciphertext"]))
    assert owner.post(path_reveal, json={"field": "password"}).status_code == 403
    unlock(owner)
    cleared = owner.patch(path, json={"version": 7, "box": None, "totp_secret": None})
    assert cleared.json()["has_totp"] is False and cleared.json()["password_count"] == 0
    assert owner.get(path).json()["box"] is None
    assert owner.post(path_reveal, json={"field": "code"}).status_code == 404


def test_vault_conflicts_validation_and_cleanup(station):
    owner = account(station, "race@home.test")
    unlock(owner)
    row, path = card(owner)
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda value: owner.patch(path, json={"version": 0, "username": value}),
                                ("reader-a", "reader-b")))
    assert sorted(result.status_code for result in results) == [200, 409]
    old = owner.get(path).json()
    assert old["version"] == 1
    for secret in ("not-base32!", "otpauth://hotp/Acme?secret=JBSWY3DPEHPK3PXP",
                   "otpauth://totp/Acme?secret=JBSWY3DPEHPK3PXP&digits=9"):
        result = owner.patch(path, json={"version": 1, "username": "bad", "totp_secret": secret})
        assert result.status_code == 422 and secret not in result.text
        assert owner.get(path).json() == old
    retired = owner.request("DELETE", path.removesuffix("/vault") + "/email-alias",
                            json={"version": row["version"], "address": row["email_alias"]["address"]})
    assert retired.status_code == 200
    assert owner.get(path).status_code == 404
    assert owner.patch(path, json={"version": 0, "username": "gone"}).status_code == 404
    with station() as db:
        assert db.get(IdentityVault, row["id"]) is None
    another, path = card(owner)
    enable(owner)
    assert owner.patch(path, json={"version": 0, "box": box(another["id"], 1, "temporary")}).status_code == 200
    with station.begin() as db:
        user = db.get(User, db.get(Identity, another["id"]).user_id)
        db.delete(user)
    with station() as db:
        assert db.get(IdentityVault, another["id"]) is None


@pytest.mark.parametrize(("algorithm", "length", "expected"), [
    ("SHA1", 20, "94287082"), ("SHA256", 32, "46119246"), ("SHA512", 64, "90693936"),
])
def test_rfc6238_vectors(algorithm, length, expected):
    key = base64.b32encode((b"1234567890" * 7)[:length]).decode().rstrip("=")
    config = totp_settings(f"otpauth://totp/Example?secret={key}&algorithm={algorithm}&digits=8&period=30")
    assert current_code(config, 59) == {"code": expected, "valid_for": 1}

