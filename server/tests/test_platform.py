import re
import base64
import hmac
import struct
from concurrent.futures import ThreadPoolExecutor
from email.message import EmailMessage

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker

from app.admin import GrantRole
from app.core import PUBLIC_URL, digest, now, open_seal
from app.db import Base, get_db
from app.main import app
from app.mail_service import accept_envelope, materialize
from app.models import Delivery, User


PASSWORD = "тестовая длинная фраза 2026"
API = "/api/v1"


@pytest.fixture
def station(tmp_path):
    engine = create_engine("sqlite:///" + (tmp_path / "platform.db").as_posix())

    @event.listens_for(engine, "connect")
    def connect(db, _):
        db.isolation_level = None
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA busy_timeout=10000")

    @event.listens_for(engine, "begin")
    def begin(db):
        db.exec_driver_sql("BEGIN IMMEDIATE")

    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)

    def session():
        with factory() as db:
            yield db

    app.dependency_overrides[get_db] = session
    try:
        yield factory
    finally:
        app.dependency_overrides.pop(get_db)
        engine.dispose()


def ticket(factory, email, action):
    with factory() as db:
        owner = db.scalar(select(User).where(User.email_digest == digest(email)))
        for job in db.scalars(select(Delivery).where(Delivery.user_id == owner.id, Delivery.kind == "service")):
            body = open_seal(job.body_text, f"delivery:{job.id}:body_text")
            found = re.search(r"action=" + action + r"#token=([\w-]+)", body)
            if found:
                return found.group(1)
    raise AssertionError("Письмо подтверждения отсутствует")


def account(station, email):
    browser = TestClient(app, base_url=PUBLIC_URL, headers={"Origin": PUBLIC_URL})
    credentials = {"email": email, "password": PASSWORD}
    signup = browser.post(API + "/auth/register", json={**credentials, "adult_consent": True})
    assert signup.status_code == 202
    assert browser.post(API + "/auth/login", json=credentials).status_code == 403
    token = ticket(station, email, "verify-email")
    assert browser.get(API + "/auth/verify-email", params={"token": token}).status_code == 405
    assert browser.post(API + "/auth/verify-email", json={"token": token}).status_code == 200
    assert browser.post(API + "/auth/verify-email", json={"token": token}).status_code == 400
    login = browser.post(API + "/auth/login", json=credentials)
    assert login.status_code == 200
    browser.headers["X-CSRF-Token"] = login.json()["csrf_token"]
    return browser


def test_alias_quota_is_atomic_and_permanent(station):
    browser = account(station, "reader@home.test")
    url = API + "/identities"
    payload = {"label":"Первый", "site_host":"https://пример.рф/catalog"}
    headers = {"Idempotency-Key":"first-identity"}
    first = browser.post(url, json=payload, headers=headers).json()
    assert browser.post(url, json=payload, headers=headers).json()["id"] == first["id"]
    assert browser.post(url, json={"label":"Другой"}, headers=headers).status_code == 409
    assert first["site_host"] == "xn--e1afmkfd.xn--p1ai"
    assert re.fullmatch(r"[a-z2-7]{16}@.+", first["email_alias"]["address"])
    assert browser.post(url, json={"label":"Второй"}).status_code == 201
    with ThreadPoolExecutor(2) as pool:
        statuses = list(pool.map(lambda label: browser.post(url, json={"label":label}).status_code, ("Третий","Ещё один")))
    assert sorted(statuses) == [201, 409]
    changed = browser.patch(f"{url}/{first['id']}/email-settings", json={"state":"disabled","version":1})
    assert changed.status_code == 200 and changed.json()["email_alias"]["state"] == "disabled"
    assert browser.patch(f"{url}/{first['id']}/email-settings", json={"state":"active","version":1}).status_code == 409
    payload = {"address":first["email_alias"]["address"], "version":2}
    assert browser.request("DELETE", f"{url}/{first['id']}/email-alias", json=payload).status_code == 403
    assert browser.post(API + "/auth/step-up", json={"password": PASSWORD}).status_code == 200
    assert browser.request("DELETE", f"{url}/{first['id']}/email-alias", json=payload).status_code == 200
    assert browser.get(url).json()["quota"] == {"used":3, "limit":3}
    assert browser.post(url, json={"label":"После удаления"}).status_code == 409


def test_owner_scope_and_csrf(station):
    one = account(station, "one@home.test")
    two = account(station, "two@home.test")
    ident = one.post(API + "/identities", json={"label":"Книги"}).json()
    path = API + "/identities/" + ident["id"]
    assert two.get(path).status_code == 404
    assert two.patch(path, json={"label":"X","version":1}).status_code == 404
    assert one.patch(path, headers={"Origin":"http://other.test"}, json={"label":"X","version":1}).status_code == 403
    assert one.patch(path, headers={"X-CSRF-Token":""}, json={"label":"X","version":1}).status_code == 403
    assert one.get(path).json()["label"] == "Книги"

    mail = EmailMessage()
    mail["Subject"], mail["From"], mail["To"] = "Заказ", "info@shop.test", ident["email_alias"]["address"]
    mail.set_content("Заказ готов")
    with station() as db:
        spool = accept_envelope(db, [mail["To"].addresses[0].addr_spec], mail.as_bytes(), "info@shop.test")
        materialize(db, spool)
    inbox = one.get(API + "/messages").json()["items"][0]
    assert inbox["body_text"].strip() == "Заказ готов"
    assert two.get(API + "/messages/" + inbox["id"]).status_code == 404
    assert two.get(API + "/messages").json()["items"] == []
    route = API + "/conversations/" + inbox["conversation_id"] + "/replies"
    payload = {"reply_to_message_id":inbox["id"], "body_text":"Спасибо"}
    headers = {"Idempotency-Key":"reply-once"}
    first = one.post(route, json=payload, headers=headers)
    assert first.status_code == 202
    assert first.json() == one.post(route, json=payload, headers=headers).json()
    assert first.json()["recipient"] == "info@shop.test"
    assert one.post(route, json={**payload,"body_text":"Новый"}, headers=headers).status_code == 409
    assert two.post(route, json=payload, headers=headers).status_code == 404
    assert one.post(path+"/blocks", json={"sender":"info@shop.test"}).status_code == 201
    assert one.get(path+"/blocks").json()["items"][0]["sender"] == "info@shop.test"


def test_forwarding_needs_confirmation_and_reset_revokes_session(station):
    browser = account(station, "one@home.test")
    api = API + "/me/forwarding"
    assert browser.post(api, json={"email":"target@destination.test"}).status_code == 202
    assert browser.get(api).json() == {"address":None, "pending_address":"target@destination.test"}
    token = ticket(station, "one@home.test", "forwarding")
    assert browser.post(api+"/confirm", json={"token":token}).json()["address"] == "target@destination.test"
    assert browser.post(api, json={"email":"replacement@destination.test"}).status_code == 202
    assert browser.get(api).json()["address"] == "target@destination.test"
    assert browser.post(API+"/auth/password-reset/request", json={"email":"one@home.test"}).status_code == 202
    token = ticket(station, "one@home.test", "reset")
    assert browser.post(API+"/auth/password-reset/confirm", json={"token":token, "password":"Другой пароль для теста"}).status_code == 200
    assert browser.get(API + "/me").status_code == 401


def test_mfa_replay_and_operator_permissions(station):
    email = "operator@home.test"
    browser = account(station, email)
    assert browser.post(API+"/auth/step-up", json={"password": PASSWORD}).status_code == 200
    setup = browser.post(API+"/me/mfa/setup").json()
    msg = struct.pack(">Q", now() // 30)
    mac = hmac.digest(base64.b32decode(setup["secret"]), msg, "sha1")
    start = mac[-1] & 15
    code = f"{(int.from_bytes(mac[start:start+4], 'big') & 0x7fffffff) % 1000000:06d}"
    confirmed = browser.post(API+"/me/mfa/confirm", json={"token": setup["token"], "code": code})
    assert confirmed.status_code == 200
    codes = confirmed.json()["recovery_codes"]
    assert browser.post(API+"/auth/step-up", json={"password": PASSWORD, "code": code}).status_code == 403
    profile = browser.get(API+"/me").json()
    assert profile["mfa_enabled"] and len(codes) == 10
    with station.begin() as db:
        db.add(GrantRole(user_id=profile["id"], role="support"))
    operator = TestClient(app, base_url=PUBLIC_URL, headers={"Origin":PUBLIC_URL})
    res = operator.post(API+"/admin/auth/login", json={"email":email, "password":PASSWORD, "code":codes[0]})
    assert res.status_code == 200 and res.json()["roles"] == ["support"]
    operator.headers["X-CSRF-Token"] = res.json()["csrf_token"]
    assert operator.get(API+"/admin/me").json() == res.json()
    assert operator.get(API+"/me").status_code == 401
    assert operator.get(API+"/messages").status_code == 401
    rows = operator.get(API+"/admin/deliveries").json()["items"]
    assert rows and set(rows[0]) == {"id","user_id","kind","state","created_at","attempts"}
    assert operator.get(API+"/admin/billing/orders").status_code == 403
    assert operator.get(API+"/admin/audit").status_code == 403
    assert operator.post(API+"/admin/auth/step-up", json={"password":PASSWORD, "code":codes[0]}).status_code == 403
    assert operator.post(API+"/admin/auth/logout").status_code == 200
    assert operator.get(API+"/admin/health").status_code == 401
