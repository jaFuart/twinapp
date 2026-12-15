from concurrent.futures import ThreadPoolExecutor

from sqlalchemy import select

from app import auth, extension_credentials as credentials
from app.core import PUBLIC_URL, now, seal
from app.models import Identity, User
from app.vault import current_code, totp_settings
from test_extension import install, pair
from test_platform import API, PASSWORD, account, station
from vault_client import KEY_ID, box, decrypt, enable


ROOT = API + "/extension/credentials/"
SITE = "https://shop.example"


def unlock(client, origin=SITE, **extra):
    return client.post(ROOT + "unlock", json={"origin": origin, "password": PASSWORD, **extra})


def call(client, endpoint, grant, origin=SITE, **extra):
    return client.post(ROOT + endpoint, json={"origin": origin, "grant": grant, **extra})


def saved_card(owner, label, site="shop.example", login="", password=None):
    enable(owner)
    item = owner.post(API + "/identities", json={"label": label, "site_host": site}).json()
    saved = owner.patch(API + "/identities/" + item["id"] + "/vault", json={
        "version": 0, "username": login, "box": box(item["id"], 1, password) if password else None,
        "totp_secret": "JBSWY3DPEHPK3PXP",
    })
    assert saved.status_code == 200
    return item["id"], item["email_alias"]["address"]


def test_choose_one_of_two_cards_only_current_password_and_exact_origin(station):
    owner = account(station, "vault-fill@private.test")
    client = pair(owner)
    assert owner.post(API + "/auth/step-up", json={"password": PASSWORD}).status_code == 200
    first, first_address = saved_card(owner, "A", login="shop-user", password="previous-value")
    second, second_address = saved_card(owner, "B", password="second-value")
    other, _ = saved_card(owner, "C", site="id.shop.example", login="foreign", password="different-value")
    vault_path = API + "/identities/" + first + "/vault"
    assert owner.patch(vault_path, json={"version": 1, "box": box(first, 2, "current-value")}).status_code == 200
    grant = unlock(client).json()["grant"]
    listing = call(client, "list", grant, origin=SITE + ":443")
    assert listing.json() == {"key_id": KEY_ID, "items": [
        {"id": first, "label": "A", "login": "shop-user", "address": first_address},
        {"id": second, "label": "B", "login": second_address, "address": second_address},
    ]}
    assert listing.headers["Cache-Control"] == "no-store"
    with station() as db:
        assert db.get(Identity, first).extension_site is None
    for different in ("https://shop.example:444", "https://id.shop.example"):
        assert call(client, "fill", grant, origin=different, identity_id=first).status_code == 403
        other_grant = unlock(client, origin=different).json()["grant"]
        assert call(client, "fill", other_grant, origin=different, identity_id=first).status_code == 404
    assert call(client, "fill", grant, identity_id=other).status_code == 404
    for ident, login, address, expected in [
        (first, "shop-user", first_address, "current-value"),
        (second, second_address, second_address, "second-value"),
    ]:
        selected = call(client, "fill", grant, identity_id=ident).json()
        encrypted = selected.pop("box")
        assert selected == {"login": login, "address": address}
        assert encrypted["id"] == ident and decrypt(encrypted)[0]["value"] == expected
    assert owner.patch(vault_path, json={"version": 2, "box": None}).status_code == 200
    assert call(client, "fill", grant, identity_id=first).status_code == 404
    assert owner.patch(API + "/identities/" + second + "/email-settings",
                       json={"state": "disabled", "version": 1}).status_code == 200
    assert call(client, "fill", grant, identity_id=second).status_code == 404
    assert call(client, "list", grant).json() == {"key_id": KEY_ID, "items": []}


def test_installation_owner_revocation_signature_and_expiry(station, monkeypatch):
    owner = account(station, "owner@private.test")
    stranger = account(station, "stranger@private.test")
    client, another, outsider = pair(owner), pair(owner), pair(stranger)
    assert unlock(install()).status_code == 401
    assert unlock(client, password="invalid").json()["error"]["code"] == "BAD_CREDENTIALS"
    assert client.post(ROOT + "list", json={"origin": SITE}).json()["error"]["code"] == "GRANT_REQUIRED"
    assert owner.post(API + "/auth/step-up", json={"password": PASSWORD}).status_code == 200
    card, _ = saved_card(owner, "Only owner", password="test-value")
    issued = unlock(client).json()
    grant = issued["grant"]
    assert now() + 590 <= issued["expires_at"] <= now() + 600
    assert outsider.post(ROOT + "unlock", headers={"Origin": PUBLIC_URL},
                         json={"origin": SITE, "password": PASSWORD}).status_code == 403
    for other_client in (another, outsider):
        assert call(other_client, "fill", grant, identity_id=card).json()["error"]["code"] == "GRANT_REQUIRED"
    outsider_grant = unlock(outsider).json()["grant"]
    assert call(outsider, "list", outsider_grant).json() == {"key_id": None, "items": []}
    assert call(outsider, "fill", outsider_grant, identity_id=card).status_code == 404
    assert call(client, "list", str(issued["expires_at"] + 600) + "." + grant.split(".")[1]).status_code == 403
    with monkeypatch.context() as clock:
        clock.setattr(credentials, "now", lambda: issued["expires_at"])
        assert call(client, "fill", grant, identity_id=card).json()["error"]["code"] == "GRANT_REQUIRED"
    for item in owner.get(API + "/me/extensions").json()["items"]:
        assert owner.delete(API + "/me/extensions/" + item["id"]).status_code == 200
    assert call(client, "list", grant).status_code == 401


def test_mfa_enrolment_replay_recovery_and_suspension(station, monkeypatch):
    owner = account(station, "factor@private.test")
    client = pair(owner)
    old_grant = unlock(client).json()["grant"]
    stamp = now()
    monkeypatch.setattr(auth, "now", lambda: stamp)
    secret = "JBSWY3DPEHPK3PXP"
    with station.begin() as db:
        user = db.scalar(select(User))
        user.totp = seal(secret, f"user:{user.id}:totp")
        backup = auth.recovery_codes(db, user)[0]
    assert call(client, "list", old_grant).status_code == 403
    assert unlock(client).json()["error"]["code"] == "MFA_REQUIRED"
    assert unlock(client, code="invalid").json()["error"]["code"] == "INVALID_MFA"
    code = current_code(totp_settings(secret), stamp)["code"]
    assert unlock(client, code=code).status_code == 200
    assert unlock(client, code=code).status_code == 403
    with ThreadPoolExecutor(2) as pool:
        attempts = list(pool.map(lambda _: unlock(client, code=backup), range(2)))
    assert sorted(result.status_code for result in attempts) == [200, 403]
    grant = next(result.json()["grant"] for result in attempts if result.status_code == 200)
    with station.begin() as db:
        db.scalar(select(User)).status = "deletion_pending"
    assert call(client, "list", grant).json()["error"]["code"] == "ACCOUNT_SUSPENDED"


def test_demo_cards_explicit_binding_and_no_other_http_sites(station, monkeypatch):
    owner = account(station, "demo@private.test")
    assert owner.post(API + "/auth/step-up", json={"password": PASSWORD}).status_code == 200
    a, _ = saved_card(owner, "A", site="shop.localhost", password="demo-a")
    b, _ = saved_card(owner, "B", site="shop.localhost", password="demo-b")
    saved_card(owner, "No password", site="shop.localhost", login="test")
    client = pair(owner)
    demo = credentials.DEMO_ORIGIN
    grant = unlock(client, origin=demo).json()["grant"]
    assert [entry["id"] for entry in call(client, "list", grant, origin=demo).json()["items"]] == [a, b]
    with station.begin() as db:
        db.get(Identity, a).extension_site = "https://shop.localhost:8443"
    assert call(client, "fill", grant, origin=demo, identity_id=a).status_code == 404
    bound = "https://shop.localhost:8443"
    other = unlock(client, origin=bound).json()["grant"]
    assert [entry["id"] for entry in call(client, "list", other, origin=bound).json()["items"]] == [a]
    for site in ("http://shop.localhost:8092", "http://other.shop.localhost:8091", "http://foo.test"):
        assert unlock(client, origin=site).status_code == 422
    monkeypatch.setenv("UKRYTIE_ENV", "production")
    assert call(client, "list", grant, origin=demo).status_code == 422


def test_password_check_shares_account_step_up_rate_limit(station):
    owner = account(station, "rate@private.test")
    client = pair(owner)
    for _ in range(12):
        assert unlock(client, password="wrong-password").status_code == 403
    assert unlock(client).status_code == 429
    assert owner.post(API + "/auth/step-up", json={"password": PASSWORD}).status_code == 429
