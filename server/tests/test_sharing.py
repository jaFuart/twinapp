from urllib.parse import parse_qs, urlsplit

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core import PUBLIC_URL, digest, now
from app.main import app
from app.models import Identity, User
from app.sharing import ContactShare, sweep_shares
from test_platform import API, PASSWORD, account, station


def issue(owner, path, fields):
    response = owner.post(path, json={"fields": fields, "hours": 1})
    assert response.status_code == 201
    result = response.json()
    url = urlsplit(result["url"])
    assert url.query == "share=contact" and url.path == "/"
    token = parse_qs(url.fragment)["token"][0]
    assert len(token) == 43 and token not in url.query
    return result, token


def test_selective_share_lifetime_and_owner_isolation(station):
    recipient = TestClient(app, base_url=PUBLIC_URL, headers={"Origin": PUBLIC_URL})
    owner = account(station, "sharing@owner.test")
    other = account(station, "other@owner.test")
    create = owner.post(API + "/identities", json={"label": "Избранный магазин", "site_host": "shop.test",
                                                   "note": "Приватная заметка"})
    row = create.json()
    card = API + "/identities/" + row["id"]
    path = card + "/shares"
    lookup = API + "/shared/resolve"
    assert recipient.get(path).status_code == 401
    assert other.get(path).status_code == 404
    assert other.post(path, json={"fields": ["email"], "hours": 1}).status_code == 404
    assert owner.post(path, json={"fields": ["email"], "hours": 1}, headers={"X-CSRF-Token": ""}).status_code == 403
    for pick in ([], ["password"], ["email", "email"]):
        assert owner.post(path, json={"fields": pick, "hours": 1}).status_code == 422
    assert owner.post(path, json={"fields": ["email"], "hours": 4}).status_code == 422
    info, token = issue(owner, path, ["email", "site"])
    with station() as db:
        item = db.get(ContactShare, info["id"])
        assert item.token_digest == digest("contact-share:" + token)
        assert all(value not in item.snapshot for value in (token, row["email_alias"]["address"], "shop.test"))
    listed = owner.get(path).json()["items"]
    assert listed == [{k: v for k, v in info.items() if k != "url"}]
    expected = {"fields": {"email": row["email_alias"]["address"], "site": "shop.test"}, "expires_at": info["expires_at"]}
    first = recipient.post(lookup, json={"token": token})
    assert first.json() == expected and first.headers["cache-control"] == "no-store"
    assert recipient.get(lookup, params={"token": token}).status_code == 405
    assert owner.patch(card, json={"version": 1, "site_host": "new-shop.test"}).status_code == 200
    assert recipient.post(lookup, json={"token": token}).json() == expected
    assert other.delete(path + "/" + info["id"]).status_code == 404
    assert owner.delete(path + "/" + info["id"], headers={"X-CSRF-Token": ""}).status_code == 403
    assert owner.delete(path + "/" + info["id"]).json() == {"revoked": True}
    revoked = recipient.post(lookup, json={"token": token})
    assert revoked.status_code == 404
    assert owner.get(path).json()["items"] == []
    info, token = issue(owner, path, ["label"])
    assert recipient.post(lookup, json={"token": token}).json()["fields"] == {"label": row["label"]}
    with station.begin() as db:
        db.get(ContactShare, info["id"]).expires_at = now()
    expired = recipient.post(lookup, json={"token": token})
    assert expired.status_code == 404 and expired.json()["error"]["code"] == revoked.json()["error"]["code"]
    assert owner.get(path).json()["items"] == []
    with station.begin() as db:
        assert sweep_shares(db, now()) == 1 and db.get(ContactShare, info["id"]) is None


def test_share_limits_unavailable_contact_and_cascade(station):
    owner = account(station, "links@owner.test")
    card = owner.post(API + "/identities", json={"label": "Магазин"}).json()
    path = API + "/identities/" + card["id"]
    lookup = API + "/shared/resolve"
    endpoint = path + "/shares"
    assert owner.post(endpoint, json={"fields": ["site"], "hours": 1}).status_code == 422
    links = [issue(owner, endpoint, ["email"]) for _ in range(5)]
    assert owner.post(endpoint, json={"fields": ["email"], "hours": 168}).status_code == 409
    assert owner.patch(path + "/email-settings", json={"state": "disabled", "version": 1}).status_code == 200
    assert owner.post(lookup, json={"token": links[0][1]}).status_code == 404
    assert owner.post(endpoint, json={"fields": ["email"], "hours": 1}).status_code == 409
    assert owner.patch(path + "/email-settings", json={"state": "active", "version": 2}).status_code == 200
    assert owner.post(lookup, json={"token": links[0][1]}).status_code == 200
    assert owner.post(API + "/auth/step-up", json={"password": PASSWORD}).status_code == 200
    assert owner.request("DELETE", path + "/email-alias",
                         json={"address": card["email_alias"]["address"], "version": 3}).status_code == 200
    assert owner.post(lookup, json={"token": links[0][1]}).status_code == 404
    with station() as db:
        assert db.scalar(select(ContactShare).where(ContactShare.identity_id == card["id"])) is None
    other = owner.post(API + "/identities", json={"label": "Второй контакт"}).json()
    _, token = issue(owner, API + "/identities/" + other["id"] + "/shares", ["label"])
    with station.begin() as db:
        db.delete(db.get(User, db.get(Identity, other["id"]).user_id))
    assert owner.post(lookup, json={"token": token}).status_code == 404
    with station() as db:
        assert db.scalar(select(ContactShare)) is None
