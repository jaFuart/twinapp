from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlsplit

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app import dataops
from app.auth import PILOT_SUFFIX
from app.core import ALIAS_DOMAIN, PUBLIC_URL, now
from app.invite import issue
from app.main import app
from app.models import Challenge, Delivery, User
from test_platform import API, PASSWORD, station, ticket
from test_registration_code import deliver


def browser():
    return TestClient(app, base_url=PUBLIC_URL, headers={"Origin": PUBLIC_URL})


def invite(factory, monkeypatch):
    monkeypatch.setenv("UKRYTIE_PAUSE_OUTBOUND", "1")
    monkeypatch.setenv("UKRYTIE_PILOT_INVITES", "1")
    with factory.begin() as db:
        link = urlsplit(issue(db))
    assert link.query == "action=invitation" and link.fragment.startswith("token=")
    return {"token": link.fragment.removeprefix("token="), "adult_consent": True, "password": PASSWORD}


def test_receive_only_invite_and_mailbox(station, monkeypatch):
    endpoint = API + "/auth/invitation"
    payload = invite(station, monkeypatch)
    client = browser()
    assert client.get(API + "/auth/methods").json() == {"email": False, "invitation": True}
    for path in ["register", "resend-verification", "password-reset/request"]:
        body = {"email": "existing@outside.test"}
        if path == "register":
            body.update(password=PASSWORD, adult_consent=True)
        assert client.post(API + "/auth/" + path, json=body).status_code == 503
    assert client.post(endpoint, json={**payload, "adult_consent": False}).status_code == 422
    assert client.post(endpoint, json={**payload, "email": "existing@outside.test"}).status_code == 422
    assert client.post(endpoint, json={**payload, "token": "wrong"}).status_code == 400
    assert client.post(endpoint, json=payload, headers={"Origin": "https://wrong.test"}).status_code == 403
    assert client.post(API + "/auth/verify-email", json={"token": payload["token"]}).status_code == 400
    login = client.post(endpoint, json=payload).json()["login"]
    assert login.endswith(PILOT_SUFFIX)
    assert client.post(endpoint, json=payload).status_code == 400
    signed_in = client.post(API + "/auth/login", json={"email": login, "password": PASSWORD})
    client.headers["X-CSRF-Token"] = signed_in.json()["csrf_token"]
    assert client.get(API + "/me/forwarding").json()["outbound_paused"] is True
    assert client.post(API + "/me/forwarding", json={"email": "me@outside.test"}).status_code == 503
    card = client.post(API + "/identities", json={"label": "Получение кода"}).json()
    deliver(station, card["email_alias"]["address"])
    inbox = client.get(API + "/messages").json()["items"]
    assert len(inbox) == 1 and inbox[0]["safe_reply"] is False
    assert client.get(API + "/messages/" + inbox[0]["id"]).json()["verification_code"] == "001234"
    with station() as db:
        assert not db.scalar(select(Delivery))
        assert len(db.scalars(select(User)).all()) == 1


def test_private_inbox_status_before_and_after_sign_in(station, monkeypatch):
    payload = invite(station, monkeypatch)
    monkeypatch.setenv("UKRYTIE_PAUSE_INBOUND", "1")
    client = browser()
    assert client.get(API + "/auth/methods").json() == {
        "email": False, "invitation": True, "inbound_paused": True}
    login = client.post(API + "/auth/invitation", json=payload).json()["login"]
    signed_in = client.post(API + "/auth/login", json={"email": login, "password": PASSWORD})
    client.headers["X-CSRF-Token"] = signed_in.json()["csrf_token"]
    state = client.get(API + "/me/forwarding").json()
    assert state["inbound_paused"] and state["outbound_paused"]
    card = client.post(API + "/identities", json={"label": "Тестовый адрес"}).json()
    assert card["email_alias"]["address"]
    monkeypatch.setenv("UKRYTIE_PAUSE_INBOUND", "0")
    assert "inbound_paused" not in client.get(API + "/auth/methods").json()
    state = client.get(API + "/me/forwarding").json()
    assert "inbound_paused" not in state and state["outbound_paused"]


def test_receive_only_guards_expiry_and_concurrency(station, monkeypatch):
    endpoint = API + "/auth/invitation"
    monkeypatch.setenv("UKRYTIE_PILOT_INVITES", "0")
    with station.begin() as db, pytest.raises(RuntimeError):
        issue(db)
    payload = invite(station, monkeypatch)
    monkeypatch.setenv("UKRYTIE_PAUSE_OUTBOUND", "0")
    assert browser().post(endpoint, json=payload).status_code == 404
    monkeypatch.setenv("UKRYTIE_PAUSE_OUTBOUND", "1")
    with station.begin() as db:
        db.scalar(select(Challenge)).expires_at = now() - 1
        db.scalar(select(User)).created_at = now() - 3700
    assert browser().post(endpoint, json=payload).status_code == 400
    monkeypatch.setattr(dataops, "SessionLocal", station)
    dataops.sweep()
    with station() as db:
        assert db.scalar(select(User)) is None and db.scalar(select(Challenge)) is None
    fresh = invite(station, monkeypatch)
    with ThreadPoolExecutor(max_workers=2) as pool:
        codes = list(pool.map(lambda _: browser().post(endpoint, json=fresh).status_code, range(2)))
    assert sorted(codes) == [200, 400]

def test_open_registration_keeps_old_logins_and_requires_an_external_mailbox(station, monkeypatch):
    client = browser()
    pilot = client.post(API + "/auth/invitation", json=invite(station, monkeypatch)).json()["login"]
    monkeypatch.setenv("UKRYTIE_PAUSE_OUTBOUND", "0")
    monkeypatch.setenv("UKRYTIE_PILOT_INVITES", "0")
    assert client.get(API + "/auth/methods").json() == {"email": True, "invitation": False}
    for address in (pilot, "test@" + ALIAS_DOMAIN.upper() + ".", "service@notify." + ALIAS_DOMAIN,
                    "b@bounce." + ALIAS_DOMAIN, "test@mx." + ALIAS_DOMAIN):
        response = client.post(API + "/auth/register",
                               json={"email": address, "password": PASSWORD, "adult_consent": True})
        assert response.status_code == 422
    login = client.post(API + "/auth/login", json={"email": pilot, "password": PASSWORD})
    assert login.status_code == 200
    client.headers["X-CSRF-Token"] = login.json()["csrf_token"]
    assert client.post(API + "/auth/step-up", json={"password": PASSWORD}).status_code == 200
    for action in ("/me/forwarding", "/me/login-email-change"):
        for address in (pilot, "mask@" + ALIAS_DOMAIN):
            assert client.post(API + action, json={"email": address}).status_code == 422
    with station() as db:
        assert db.scalar(select(Delivery)) is None
        assert len(db.scalars(select(User)).all()) == 1
    external = "owner@separate.test"
    credentials = {"email": external, "password": PASSWORD}
    response = browser().post(API + "/auth/register", json={**credentials, "adult_consent": True})
    assert response.status_code == 202
    token = ticket(station, external, "verify-email")
    assert browser().post(API + "/auth/verify-email", json={"token": token}).status_code == 200
    assert browser().post(API + "/auth/login", json=credentials).status_code == 200
