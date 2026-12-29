import pytest
from sqlalchemy import select
from fastapi.testclient import TestClient

from app.core import PUBLIC_URL
from app.main import app
from app.models import Message
from app.signup_mail_code import owner_verification_code, registration_code
from test_platform import API, PASSWORD, account, station
from test_registration_code import deliver


@pytest.mark.parametrize(("agent", "name"), [("Twin-Android/1", "Твин для Android"),
                                             ("Twin-iOS/1", "Твин для iOS")])
def test_mobile_session_can_be_recognized_and_revoked(station, agent, name):
    email = "mobile-session@private.test"
    owner = account(station, email)
    with TestClient(app, base_url=PUBLIC_URL, headers={"Origin": PUBLIC_URL, "User-Agent": agent}) as phone:
        assert phone.get(API + "/identities").status_code == 401
        assert phone.post(API + "/auth/login", json={"email": email, "password": PASSWORD}).status_code == 200
        devices = owner.get(API + "/me/sessions").json()["items"]
        mobile = next(item for item in devices if item["name"] == name)
        assert not mobile["current"] and any(item["current"] and item["name"] == "Браузер" for item in devices)
        assert phone.get(API + "/identities").status_code == 200
        assert owner.delete(API + "/me/sessions/" + mobile["id"]).status_code == 200
        assert phone.get(API + "/identities").status_code == 401


def test_android_combined_inbox_is_paginated_and_owner_scoped(station):
    owner = account(station, "combined-orders@private.test")
    other = account(station, "separate-orders@private.test")
    first, second, unrelated = [
        client.post(API + "/identities", json={"label": label}).json()
        for client, label in ((owner, "Магазин"), (owner, "Доставка"), (other, "Магазин"))
    ]
    for card in (first, second, unrelated):
        deliver(station, card["email_alias"]["address"], subject="Заказ № 421 в пути", body="Код выдачи 000000")
    deliver(station, first["email_alias"]["address"], subject="Кассовый чек", reason="quarantine")
    url = API + "/messages"
    first_page = owner.get(url, params={"inbox_summary": "true", "limit": 1}).json()
    assert first_page["next_cursor"]
    second_page = owner.get(url, params={
        "inbox_summary": "true", "limit": 1, "cursor": first_page["next_cursor"],
    }).json()
    assert second_page["next_cursor"] is None
    rows = first_page["items"] + second_page["items"]
    assert len({row["id"] for row in rows}) == len(rows) == 2
    assert {row["identity_id"] for row in rows} == {first["id"], second["id"]}
    assert all(row["subject"] == "Заказ № 421 в пути" and row["state"] == "inbox" for row in rows)
    assert all(not {"body_text", "verification_code", "attachments"}.intersection(row) for row in rows)
    query = {"inbox_summary": "true", "limit": 100}
    assert owner.get(url, params=query).json()["items"] == rows
    isolated = other.get(url, params=query).json()["items"]
    assert [row["identity_id"] for row in isolated] == [unrelated["id"]]


def test_mobile_inbox_summary_and_owner_code(station):
    owner = account(station, "mobile-reader@private.test")
    other = account(station, "mobile-other@private.test")
    card = owner.post(API + "/identities", json={"label": "Магазин"}).json()
    second = owner.post(API + "/identities", json={"label": "Книги"}).json()
    address = card["email_alias"]["address"]
    deliver(station, address, subject="Письмо из магазина", body="Код подтверждения: 000917")
    deliver(station, address, subject="Email verification", body="Code: 123456 or 223344")
    deliver(station, address, subject="Confirm your email", body="Code: 330011", reason="quarantine")
    deliver(station, second["email_alias"]["address"])
    url = API + "/messages"
    query = {"identity_id": card["id"], "inbox_summary": "true", "limit": 1}
    page = owner.get(url, params=query).json()
    assert len(page["items"]) == 1 and page["next_cursor"]
    later = owner.get(url, params={**query, "cursor": page["next_cursor"]}).json()
    assert len(later["items"]) == 1 and later["next_cursor"] is None
    summaries = page["items"] + later["items"]
    assert {row["subject"] for row in summaries} == {"Письмо из магазина", "Email verification"}
    for row in summaries:
        assert row["identity_id"] == card["id"] and row["state"] == "inbox"
        assert "body_text" not in row and "verification_code" not in row
        path = url + "/" + row["id"]
        response = owner.get(path)
        expected = "000917" if row["subject"] == "Письмо из магазина" else None
        assert response.json()["verification_code"] == expected
        assert response.headers["cache-control"] == "no-store"
        assert other.get(path).status_code == 404
    assert other.get(url, params=query).status_code == 404
    full_rows = owner.get(url, params={"identity_id": card["id"]}).json()["items"]
    assert len(full_rows) == 3 and all("body_text" in row for row in full_rows)
    held = next(row for row in full_rows if row["state"] == "quarantine")
    assert owner.get(url + "/" + held["id"]).json()["verification_code"] is None
    with station.begin() as db:
        sent = db.scalar(select(Message).where(Message.id == summaries[0]["id"]))
        sent.direction = "out"
    remaining = owner.get(url, params=query).json()
    assert [row["id"] for row in remaining["items"]] == [summaries[1]["id"]]
    assert remaining["next_cursor"] is None
    assert owner.get(url + "/" + summaries[0]["id"]).json()["verification_code"] is None


@pytest.mark.parametrize(("body", "expected"), [
    ("Your verification code is 001234. Order #12345.", "001234"),
    ("Код для входа: 0912", "0912"),
    ("Your one-time password is 87654321", "87654321"),
    ("Order code: 12345", None),
    ("Подтверждение получено. Номер заказа: 001234", None),
    ("001234", None),
    ("Код подтверждения: 001234 или 223344", None),
    ("Your verification code is 001234. Your code is 223344.", None),
    ("Код подтверждения: 123456789", None),
])
def test_owner_label_without_signup_never_broadens_extension(body, expected):
    subject = "Сообщение от магазина"
    assert owner_verification_code(subject, body) == expected
    result = registration_code(subject, body)
    assert result is None or result == {"state": "unavailable"}
