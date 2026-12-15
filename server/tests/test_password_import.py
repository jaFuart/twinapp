import json
from concurrent.futures import ThreadPoolExecutor

from sqlalchemy import select

from app import password_import
from app.core import fail, now, uid
from app.dataops import export_rows
from app.models import Identity, User
from app.vault import IdentityVault, vault_contents
from test_extension import pair, site
from test_extension_credentials import call, unlock as unlock_extension
from test_platform import API, PASSWORD, account, station
from vault_client import KEY_ID, box, decrypt, enable


ROOT = API + "/imports/chrome/"


def source(n, username, origin="https://shop.example", password="test-website-secret", name=""):
    return {"row": n, "name": name, "origin": origin, "username": username, "box": box(uid(), 1, password)}


def preview(owner, rows):
    rows = [{key: value for key, value in row.items() if key != "box"} for row in rows]
    return owner.post(ROOT + "preview", json={"rows": rows})


def commit(owner, rows):
    return owner.post(ROOT + "commit", json={"rows": rows})


def statuses(response):
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    return [item["status"] for item in response.json()["items"]]


def unlock(owner):
    assert owner.post(API + "/auth/step-up", json={"password": PASSWORD}).status_code == 200
    enable(owner)


def test_preview_is_read_only_and_commit_preserves_fields(station):
    owner = account(station, "import-preview@local.test")
    unlock(owner)
    password = '  пример, "пароль"\r\n second-line  '
    rows = [source(2, "Login", "HTTPS://SHOP.EXAMPLE:443/", password, "Название" * 17),
            source(3, "Login"), source(4, "login"), source(5, " Login ")]
    plan = preview(owner, rows)
    assert statuses(plan) == ["new", "duplicate_file", "new", "new"]
    assert plan.json()["items"][0]["origin"] == "https://shop.example"
    assert plan.json()["items"][0]["label"] == rows[0]["name"][:80]
    assert plan.json()["remaining"] == 3
    before = owner.get(API + "/identities").json()
    assert not before["items"] and before["quota"]["used"] == 0
    saved = commit(owner, rows)
    assert statuses(saved) == ["created", "duplicate_file", "created", "created"]
    assert saved.json()["remaining"] == 0 and "second-line" not in saved.text
    assert statuses(commit(owner, [source(2, "Login", password="changed-value")])) == ["duplicate_existing"]
    with station() as db:
        rows = list(db.execute(select(Identity, IdentityVault)
                               .join(IdentityVault, IdentityVault.identity_id == Identity.id)))
        assert len(rows) == 3
        decoded = {}
        for contact, vault in rows:
            assert contact.login_origin == "https://shop.example" and contact.extension_site is None
            data, _ = vault_contents(vault, contact.user_id, contact.id)
            assert "passwords" not in data and data["box"]["id"] == contact.id
            decoded[data["username"]] = decrypt(data["box"])
            assert "second-line" not in vault.contents
        assert set(decoded) == {"Login", "login", " Login "}
        assert [item["value"] for item in decoded["Login"]] == [password]
        exported = json.dumps(list(export_rows(db, db.scalar(select(User)), now())))
        assert "test-website-secret" not in exported and "second-line" not in exported


def test_wrong_owner_legacy_and_disabled_cards(station):
    owner = account(station, "import-owner@local.test")
    other = account(station, "import-other@local.test")
    unlock(owner)
    unlock(other)
    manual = owner.post(API + "/identities", json={"label": "Старый", "site_host": "shop.localhost"}).json()
    path = API + "/identities/" + manual["id"]
    original = box(manual["id"], 1, "old-password")
    assert owner.patch(path + "/vault", json={"version": 0, "box": original}).status_code == 200
    assert owner.patch(path + "/email-settings", json={"version": manual["version"], "state": "disabled"}).is_success
    alias = manual["email_alias"]["address"]
    rows = [source(2, "", "https://shop.localhost"), source(3, alias, "http://shop.localhost:8091"),
            source(4, alias, "https://shop.localhost:8443"), source(5, "", "http://shop.localhost")]
    assert statuses(preview(owner, rows)) == ["duplicate_existing", "duplicate_existing", "new", "new"]
    assert statuses(preview(other, rows)) == ["new"] * 4
    assert statuses(commit(owner, rows[:2])) == ["duplicate_existing", "duplicate_existing"]
    assert owner.get(path + "/vault").json()["box"] == original
    # A formerly browser-issued card is restricted to its explicit origin, including its port.
    with station.begin() as db:
        db.get(Identity, manual["id"]).extension_site = "https://shop.localhost:9443"
    assert statuses(preview(owner, [source(2, "", "https://shop.localhost:9443"), *rows[:2]])) == [
        "duplicate_existing", "new", "new"]
    current = owner.get(path).json()
    assert owner.request("DELETE", path + "/email-alias",
                         json={"version": current["version"], "address": alias}).is_success
    assert statuses(preview(owner, [source(2, "", "https://shop.localhost:9443")])) == ["new"]


def test_rechecks_quota_and_deduplicates_concurrent_commits(station):
    owner = account(station, "import-race@local.test")
    unlock(owner)
    rows = [source(i + 2, name) for i, name in enumerate(("one", "two", "three", "four"))]
    assert statuses(preview(owner, rows)) == ["new"] * 4
    assert owner.post(API + "/identities", json={"label": "Использовано после просмотра"}).is_success
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda _: statuses(commit(owner, rows)), range(2)))
    assert sorted(results) == sorted([
        ["created", "created", "quota", "quota"], ["duplicate_existing", "duplicate_existing", "quota", "quota"]])
    assert owner.get(API + "/identities").json()["quota"]["used"] == 3


def test_extension_alias_list_and_fill_respect_imported_scheme_and_port(station):
    owner = account(station, "import-extension@local.test")
    unlock(owner)
    client = pair(owner)
    demo, secure = "http://shop.localhost:8091", "https://shop.localhost:8443"
    expected = {demo: "demo-password", secure: "secure-password"}
    rows = [source(i, "shared", origin, value) for i, (origin, value) in enumerate(expected.items(), 2)]
    assert statuses(commit(owner, rows)) == ["created", "created"]
    cards = {card["login_origin"]: card for card in owner.get(API + "/identities").json()["items"]}
    unrelated = ("https://shop.localhost", "https://shop.localhost:8091")
    for origin in unrelated:
        assert site(client, "lookup", origin).json()["state"] == "absent"
        grant = unlock_extension(client, origin).json()["grant"]
        assert call(client, "list", grant, origin).json() == {"items": [], "key_id": KEY_ID}
        for card in cards.values():
            assert call(client, "fill", grant, origin, identity_id=card["id"]).status_code == 404
    for origin, wrong_origin in ((demo, secure), (secure, demo)):
        card = cards[origin]
        address = card["email_alias"]["address"]
        grant = unlock_extension(client, origin).json()["grant"]
        assert [item["id"] for item in call(client, "list", grant, origin).json()["items"]] == [card["id"]]
        selected = call(client, "fill", grant, origin, identity_id=card["id"]).json()
        assert decrypt(selected.pop("box"))[0]["value"] == expected[origin]
        assert selected == {"login": "shared", "address": address}
        assert call(client, "fill", grant, origin, identity_id=cards[wrong_origin]["id"]).status_code == 404
        assert site(client, "lookup", origin).json()["address"] == address
    assert all(site(client, "lookup", origin).json()["state"] == "absent" for origin in unrelated)


def test_step_up_inputs_and_partial_rejection(station):
    owner = account(station, "import-inputs@local.test")
    valid = source(2, "", origin="https://пример.рф:9443", password="  ")
    assert preview(owner, [valid]).json()["error"]["code"] == "STEP_UP_REQUIRED"
    assert commit(owner, [valid]).status_code == 403
    unlock(owner)
    assert owner.post(ROOT + "preview", json={"rows": [valid]}).status_code == 422
    assert owner.post(ROOT + "commit", headers={"X-CSRF-Token": ""}, json={"rows": [valid]}).status_code == 403
    assert commit(owner, [valid] * 101).status_code == 422
    broken = [source(3, "a", "https://user:DO-NOT-ECHO@example.org"),
              source(4, "b", "https://shop.example/page?token=DO-NOT-ECHO"),
              source(5, "c", "android://shop.example"), source(6, "x" * 255),
              source(7, "d", name="bad\x00name"), source(8, "bad\x00login")]
    result = commit(owner, broken + [valid])
    assert statuses(result) == ["invalid"] * len(broken) + ["created"]
    assert "DO-NOT-ECHO" not in result.text
    assert result.json()["items"][-1]["origin"] == "https://xn--e1afmkfd.xn--p1ai:9443"
    assert result.json()["items"][-1]["label"] == "xn--e1afmkfd.xn--p1ai"
    assert result.json()["remaining"] == 2


def test_failed_allocation_rolls_back_whole_batch(station, monkeypatch):
    owner = account(station, "import-retry@local.test")
    unlock(owner)
    allocate = password_import.allocate_identity

    def fail_second(db, user, label, site, *, identity_id):
        if label == "broken":
            fail(503, "ALIAS_UNAVAILABLE", "Попробуйте ещё раз")
        return allocate(db, user, label, site, identity_id=identity_id)

    monkeypatch.setattr(password_import, "allocate_identity", fail_second)
    rows = [source(2, "one"), source(3, "two", name="broken")]
    assert commit(owner, rows).status_code == 503
    assert owner.get(API + "/identities").json()["quota"]["used"] == 0
    monkeypatch.setattr(password_import, "allocate_identity", allocate)
    assert statuses(commit(owner, rows)) == ["created", "created"]
