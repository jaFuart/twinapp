from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app import extension
from app.core import PUBLIC_URL, now
from app.main import app
from app.models import ExtensionAccess, ExtensionPairing, Identity, User
from test_platform import API, PASSWORD, account, station


def install():
    return TestClient(app, base_url=PUBLIC_URL, headers={"Origin": extension.EXTENSION_ORIGIN})


def pair(browser):
    client = install()
    response = client.post(API + "/extension/pair/start", json={})
    assert response.status_code == 201
    request = response.json()
    secret = {"device_secret": request["device_secret"]}
    path = API + "/extension/pair/exchange"
    assert client.post(path, json=secret).status_code == 202
    approved = browser.post(API + "/me/extensions/approve", json={"code": request["user_code"]})
    assert approved.status_code == 200 and approved.json() == {"linked": True}
    grant = client.post(path, json=secret)
    assert grant.status_code == 200
    assert client.post(path, json=secret).status_code == 410
    client.headers["Authorization"] = "Bearer " + grant.json()["token"]
    return client


def site(client, action, origin="https://shop.example"):
    return client.post(API + "/extension/site/" + action, json={"origin": origin})


def test_pairing_origin_expiry_revocation_and_scope(station):
    owner = account(station, "owner@login.test")
    outsider = account(station, "other@login.test")
    path = API + "/extension/pair/start"
    assert owner.post(path, json={}).status_code == 403
    client = install()
    assert client.post(path, json={}, headers={"Origin": "https://shop.example"}).status_code == 403
    preflight = client.options(path, headers={"Access-Control-Request-Method": "POST"})
    assert preflight.headers["Access-Control-Allow-Origin"] == extension.EXTENSION_ORIGIN
    assert "Access-Control-Allow-Credentials" not in preflight.headers
    expired = client.post(path, json={}).json()
    with station.begin() as db:
        item = db.scalar(select(ExtensionPairing))
        assert item.device_digest != expired["device_secret"] and item.code_digest != expired["user_code"]
        item.expires_at = now() - 1
    assert owner.post(API + "/me/extensions/approve", json={"code": expired["user_code"]}).status_code == 410
    assert client.post(API + "/extension/pair/exchange", json={"device_secret": expired["device_secret"]}).status_code == 410
    client = pair(owner)
    assert "access-control-allow-credentials" not in site(client, "lookup").headers
    assert client.get(API + "/messages").status_code == 403
    assert client.get(API + "/messages", headers={"Origin": PUBLIC_URL}).status_code == 401
    assert owner.post(API + "/extension/site/lookup", json={"origin": "https://shop.example"},
                      headers={"Origin": extension.EXTENSION_ORIGIN}).status_code == 401
    installations = owner.get(API + "/me/extensions").json()["items"]
    assert len(installations) == 1 and "token_digest" not in installations[0]
    assert outsider.get(API + "/me/extensions").json()["items"] == []
    endpoint = API + "/me/extensions/" + installations[0]["id"]
    assert outsider.delete(endpoint).status_code == 404
    assert owner.delete(endpoint, headers={"X-CSRF-Token": ""}).status_code == 403
    assert owner.delete(endpoint).status_code == 200
    assert site(client, "lookup").status_code == 401


def test_registration_concurrency_reuse_disabled_and_tombstone(station):
    owner = account(station, "owner@login.test")
    client = pair(owner)
    origin = "http://shop.localhost:8091"
    assert site(client, "lookup", origin).json()["state"] == "absent"
    with ThreadPoolExecutor(4) as threads:
        responses = list(threads.map(lambda _: site(client, "create", origin), range(4)))
    assert all(r.status_code == 200 for r in responses)
    addresses = {r.json()["address"] for r in responses}
    assert len(addresses) == 1 and next(iter(addresses)).endswith(".test")
    r = site(client, "lookup", origin).json()
    assert r == {"site_host": "shop.localhost", "state": "active", "address": next(iter(addresses))}
    for other in ("http://other.shop.localhost:8091", "http://shop.localhost:8092", "https://shop.localhost:8091"):
        assert site(client, "lookup", other).json()["state"] == "absent"
    with station() as db:
        assert db.scalar(select(func.count()).select_from(Identity)) == db.scalar(select(User.aliases_issued)) == 1
    row = owner.get(API + "/identities").json()["items"][0]
    item = API + "/identities/" + row["id"]
    assert owner.patch(item + "/email-settings", json={"state": "disabled", "version": row["version"]}).status_code == 200
    assert site(client, "lookup", origin).json() == {"site_host":"shop.localhost","state":"disabled","address":None}
    assert site(client, "create", origin).status_code == 409
    assert owner.post(API + "/auth/step-up", json={"password": PASSWORD}).status_code == 200
    assert owner.request("DELETE", item + "/email-alias", json={"address": r["address"], "version": 2}).status_code == 200
    assert site(client, "lookup", origin).json()["state"] == "deleted"
    assert site(client, "create", origin).status_code == 409
    assert owner.get(API + "/identities").json()["quota"]["used"] == 1


def test_existing_cards_isolation_ambiguity_and_quotas(station):
    one, two = account(station, "one@login.test"), account(station, "two@login.test")
    a, b = pair(one), pair(two)
    legacy = one.post(API + "/identities", json={"label":"Книги", "site_host":"shop.example"}).json()
    assert site(a, "lookup", "https://shop.example:443").json()["address"] == legacy["email_alias"]["address"]
    assert site(a, "create").json()["address"] == legacy["email_alias"]["address"]
    assert site(b, "lookup").json()["state"] == "absent"
    assert site(b, "create").json()["address"] != legacy["email_alias"]["address"]
    for name in ("Марка 1", "Марка 2"):
        assert one.post(API+"/identities", json={"label":name, "site_host":"many.example"}).status_code == 201
    assert site(a, "lookup", "https://many.example").json()["state"] == "ambiguous"
    assert site(a, "create", "https://many.example").status_code == 409
    assert site(a, "create", "https://new.example").json()["error"]["code"] == "QUOTA_EXCEEDED"
    assert one.post(API + "/auth/logout-all").status_code == 200
    assert site(a, "create").status_code == 401
    assert b.post(API + "/extension/disconnect", json={}).status_code == 200
    assert site(b, "lookup").status_code == 401


def test_account_changes_and_expired_access(station):
    browser = account(station,"owner@login.test")
    client = pair(browser)
    with station.begin() as db:
        db.scalar(select(ExtensionAccess)).expires_at = now()-1
    assert site(client,"lookup").status_code == 401
    active = pair(browser)
    assert browser.post(API+"/auth/step-up", json={"password":PASSWORD}).status_code == 200
    assert browser.post(API+"/me/deletion", json={"confirmed":True}).status_code == 200
    assert site(active,"create").status_code == 401
    assert browser.delete(API+"/me/deletion").status_code == 200
    assert site(active,"lookup").status_code == 401


@pytest.mark.parametrize("value", ["http://shop.example", "https://shop.example/path", "https://shop.example/?secret=x",
                                   "https://shop.example#fragment", "https://user:pass@shop.example",
                                   "https://shop.example:99999", "javascript://shop.example", "https://127.0.0.2"])
def test_origin_validation(value):
    with pytest.raises(HTTPException):
        extension.canonical_site(value)


def test_production_validation(monkeypatch):
    monkeypatch.setattr(extension, "PRODUCTION", True)
    with pytest.raises(HTTPException):
        extension.canonical_site("http://shop.localhost:8091")
    assert extension.canonical_site("https://xn--e1afmkfd.xn--p1ai:443") == (
        "https://xn--e1afmkfd.xn--p1ai", "xn--e1afmkfd.xn--p1ai")

