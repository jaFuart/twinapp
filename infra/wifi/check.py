"""Verify the running Android Wi-Fi gateway using a fresh local test account."""
import argparse
import http.client
from http.cookiejar import CookieJar
from http.cookies import SimpleCookie
import ipaddress
import json
import secrets
import ssl
import sys
import time
from urllib.request import build_opener, HTTPCookieProcessor, ProxyHandler, Request
from uuid import uuid4

from start import ROOT, STATE, host_port

sys.path.insert(0, str(ROOT / "android" / "tests"))
sys.path.insert(0, str(ROOT / "web" / "tests"))
from local_mail import ORIGIN, new_account, post_json, shop_form
from vault_fixture import encrypt_box, new_vault, passwords


def check_registration(request, headers, target, key, card=None):
    base = "/api/v1/mobile/autofill/"
    plan, _ = request("POST", base + "registration-status", 200, headers=headers, data=target)
    password = secrets.token_urlsafe(24)
    ident = card["id"] if card else str(uuid4())
    packet = encrypt_box(key, ident, 1, password)
    body = target | {"box": packet}
    assert plan["key_id"] == packet["key_id"] and plan["version"] == 0
    if card:
        assert plan["state"] == "empty" and plan["id"] == ident and plan["address"] == card["email_alias"]["address"]
        body["expected_id"] = card["id"]
    else:
        assert plan["state"] == "new"
    rejected, _ = request("POST", base + "registration", 422, headers=headers, data=body | {"max_address_length": 2})
    assert rejected["error"]["code"] == "ADDRESS_LENGTH_UNSUPPORTED"
    assert request("POST", base + "registration-status", 200, headers=headers, data=target)[0] == plan
    saved, _ = request("POST", base + "registration", 200, headers=headers, data=body)
    assert ident == saved["id"]
    address = saved["address"]
    assert saved["status"] == ("saved" if card else "created") and "@" in address
    if card:
        assert ident == card["id"] and address == plan["address"]
    assert request("POST", base + "registration-status", 200, headers=headers, data=target)[0] == {
        "state": "saved", "id": ident, "address": address, "key_id": packet["key_id"], "version": 1, "box": packet}
    assert request("POST", base + "registration", 200, headers=headers, data=body)[0] == {
        "status": "unchanged", "id": ident, "address": address}
    other = encrypt_box(key, ident, 1, secrets.token_urlsafe(24))
    request("POST", base + "registration", 409, headers=headers, data=body | {"box": other})
    selected = target | {"identity_id": ident}
    pair, _ = request("POST", base + "fill", 200, headers=headers, data=selected)
    assert pair["login"] == address and "password" not in pair
    assert passwords(key, ident, pair | {"version": 1}) == [password]


def check_password_save(request, authorized, session, web, native, existing_id, key):
    base = "/api/v1/mobile/autofill/"
    existing = web | {"login": "wifi-shopper"}
    request("POST", base + "save-options", 403, headers=session, data=existing)
    options, _ = request("POST", base + "save-options", 200, headers=authorized, data=existing)
    candidate, = options["items"]
    assert candidate["id"] == existing_id and not options["can_create"] and "password" not in candidate
    assert "@" in candidate["address"]
    next_version = candidate["version"] + 1
    password = secrets.token_urlsafe(24)
    change = existing | {"identity_id": existing_id, "version": candidate["version"],
                         "action": "update", "box": encrypt_box(key, existing_id, next_version, password)}
    for expected in ["updated", "unchanged"]:
        assert request("POST", base + "save", 200, headers=authorized, data=change)[0] == {
            "id": existing_id, "status": expected}
    stale = encrypt_box(key, existing_id, next_version, secrets.token_urlsafe(24))
    request("POST", base + "save", 409, headers=authorized, data=change | {"box": stale})
    filled, _ = request("POST", base + "fill", 200, headers=authorized, data=web | {"identity_id": existing_id})
    assert "password" not in filled and passwords(key, existing_id, filled | {"version": next_version}) == [password]

    login = native | {"login": "wifi-app-user"}
    assert request("POST", base + "save-options", 200, headers=authorized, data=login)[0] == {
        "items": [], "can_create": True, "key_id": change["box"]["key_id"]}
    new_secret = secrets.token_urlsafe(24)
    new = login | {"action": "create", "app_label": "Wi-Fi Shop", "box": encrypt_box(key, str(uuid4()), 1, new_secret)}
    saved, _ = request("POST", base + "save", 200, headers=authorized, data=new)
    assert saved["status"] == "created"
    assert request("POST", base + "save", 200, headers=authorized, data=new)[0] == {
        "id": saved["id"], "status": "unchanged"}
    selected = native | {"identity_id": saved["id"]}
    filled, _ = request("POST", base + "fill", 200, headers=authorized, data=selected)
    assert filled["login"] == new["login"] and "password" not in filled
    assert passwords(key, saved["id"], filled | {"version": 1}) == [new_secret]
    request("POST", base + "fill", 404, headers=authorized, data=selected | {"cert_sha256": "b2" * 32})
    request("POST", base + "fill", 404, headers=authorized, data=web | {"identity_id": saved["id"]})


def check_reminders(request, authorized, session, mask_id):
    collection = "/api/v1/me/reminders"
    draft = {"name": "Local plan", "amount_minor": 29990, "first_date": "2028-01-31",
             "interval": "month", "identity_id": mask_id, "notice_days": 3,
             "card_name": "Main", "last4": "0019", "active": True}
    request("GET", collection, 401)
    request("POST", collection, 403, headers=session, data=draft)
    key = {**authorized, "Idempotency-Key": str(uuid4())}
    row, _ = request("POST", collection, 201, headers=key, data=draft)
    assert request("POST", collection, 201, headers=key, data=draft)[0] == row
    request("POST", collection, 409, headers=key, data=draft | {"amount_minor": 1})
    assert request("GET", collection, 200, headers=session)[0]["items"] == [row]
    path = collection + "/" + row["id"]
    change = draft | {"amount_minor": 55000, "version": row["version"]}
    for method in ("PATCH", "DELETE"):
        request(method, path, 403, headers=session, data=change)
        request(method, path, 403, headers=authorized | {"Origin": "https://other.invalid"}, data=change)
        request(method, path, 403, headers={k: v for k, v in authorized.items() if k != "Origin"}, data=change)
        request(method, collection, 404, headers=authorized, data=change)
        request(method, collection + "/invalid", 404, headers=authorized, data=change)
    changed = request("PATCH", path, 200, headers=authorized, data=change)[0]
    assert changed["version"] == 2 and changed["amount_minor"] == 55000
    request("PATCH", path, 409, headers=authorized, data=change)
    request("DELETE", path, 409, headers=authorized, data={"version": 1})
    assert request("DELETE", path, 200, headers=authorized, data={"version": 2})[0]["removed"]
    assert request("GET", collection, 200, headers=session)[0]["items"] == []
    print("PASS calendar create, retry, edit conflict, deletion, allowed methods and origin checks")


def check(ip, port):
    origin = "https://" + host_port(ip, port)
    trust = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    trust.load_verify_locations(cafile=str(STATE / ip / "server.crt"))

    def request(method, path, status, *, headers=None, data=None):
        connection = http.client.HTTPSConnection(ip, port, context=trust, timeout=5)
        try:
            connection.request(method, path, body=json.dumps(data).encode() if data is not None else None,
                               headers={"Content-Type": "application/json", **(headers or {})})
            reply = connection.getresponse()
            body = reply.read()
            assert reply.status == status, (method, path, reply.status, status)
            assert "no-store" in reply.headers["Cache-Control"]
            assert "Access-Control-Allow-Origin" not in reply.headers
            return (json.loads(body) if reply.headers.get_content_type() == "application/json" else None), reply.headers
        finally:
            connection.close()

    ready = "/api/v1/health/ready"
    assert request("GET", ready, 200)[0]["ok"]
    request("GET", ready, 421, headers={"Host": "localhost:8080"})
    request("GET", ready, 403, headers={"Origin": "https://other.invalid"})
    request("GET", "/api/v1/identities", 401)
    request("POST", "/api/v1/auth/login", 403, data={})
    request("POST", "/api/v1/auth/login", 403, headers={"Origin": "http://localhost:8080"}, data={})
    for path in ["/", "/api/openapi.json", "/api/v1/auth/register", "/api/v1/admin/auth/login"]:
        request("POST", path, 404, headers={"Origin": origin}, data={})
    request("OPTIONS", "/api/v1/auth/login", 404, headers={"Origin": origin})
    request("DELETE", "/api/v1/identities", 404, headers={"Origin": origin})

    email, password = new_account(build_opener(ProxyHandler({})))
    login, response = request("POST", "/api/v1/auth/login", 200, headers={"Origin": origin},
                              data={"email": email, "password": password})
    cookie = SimpleCookie(response["Set-Cookie"])["ukrytie_session"]
    assert cookie["secure"] and cookie["httponly"] and cookie["samesite"].lower() == "strict"
    session = {"Cookie": "ukrytie_session=" + cookie.value, "Origin": origin}
    authorized = {**session, "X-CSRF-Token": login["csrf_token"]}
    new_card = {"label": "Wi-Fi QA", "site_host": "shop.localhost"}
    request("POST", "/api/v1/identities", 403, headers=session, data=new_card)
    created, _ = request("POST", "/api/v1/identities", 201, headers=authorized, data=new_card)
    card_path = "/api/v1/identities/" + created["id"]
    check_reminders(request, authorized, session, created["id"])
    assert request("GET", card_path, 200, headers=session)[0]["label"] == new_card["label"]
    assert request("GET", "/api/v1/messages?inbox_summary=true&identity_id=" + created["id"],
                   200, headers=session)[0]["items"] == []
    request("GET", card_path + "/blocks", 404, headers=session)
    autofill = "/api/v1/mobile/autofill/"
    web = {"origin": "https://shop.localhost"}
    native = {"package_name": "test.ukrytie.shop", "cert_sha256": "a1" * 32}
    request("POST", autofill + "list", 403, headers=session, data=web)
    request("POST", autofill + "registration-status", 403, headers=session, data=web)
    request("POST", "/api/v1/auth/step-up", 200, headers=authorized, data={"password": password})
    cabinet = build_opener(ProxyHandler({}), HTTPCookieProcessor(CookieJar()))
    csrf = post_json(cabinet, "auth/login", {"email": email, "password": password})["csrf_token"]
    post_json(cabinet, "auth/step-up", {"password": password}, csrf)
    key, key_id = new_vault()
    post_json(cabinet, "vault/key", {"key_id": key_id, "items": []}, csrf)
    request("POST", "/api/v1/vault/key/legacy", 404, headers=authorized, data={})
    check_registration(request, authorized, web, key, created)
    # Verify a subsequent cabinet edit also reaches Android's ordinary login picker.
    secret = secrets.token_urlsafe(24)
    draft = json.dumps({"version": 1, "username": "wifi-shopper", "box": encrypt_box(key, created["id"], 2, secret)}).encode()
    edit = Request(ORIGIN + card_path + "/vault", data=draft, method="PATCH",
                   headers={"Content-Type": "application/json", "Origin": ORIGIN, "X-CSRF-Token": csrf})
    with cabinet.open(edit, timeout=8) as response:
        assert response.status == 200
    cards, _ = request("POST", autofill + "list", 200, headers=authorized, data=web)
    assert len(cards["items"]) == 1 and cards["items"][0]["id"] == created["id"] and "password" not in cards["items"][0]
    for path in ["/vault", "/vault/reveal"]:
        request("POST", card_path + path, 404, headers=authorized, data={})
    selected = {"identity_id": created["id"]}
    filled = request("POST", autofill + "fill", 200, headers=authorized, data=web | selected)[0]
    assert "password" not in filled and passwords(key, created["id"], filled | {"version": 2}) == [secret]
    request("POST", autofill + "fill", 404, headers=authorized, data=native | selected)
    request("POST", autofill + "bind", 200, headers=authorized, data=native | selected)
    assert request("POST", autofill + "fill", 200, headers=authorized, data=native | selected)[0]["login"] == "wifi-shopper"
    request("POST", autofill + "unbind", 200, headers=authorized, data=native | selected)
    request("POST", autofill + "fill", 404, headers=authorized, data=native | selected)
    check_password_save(request, authorized, session, web, native, created["id"], key)
    check_registration(request, authorized, native | {"package_name": "test.ukrytie.registration"}, key)
    assert request("GET", "/api/v1/identities", 200, headers=session)[0]["quota"]["used"] == 3
    feed = "/api/v1/mobile/notifications"
    request("POST", feed + "/subscribe", 403, headers=session, data={})
    ticket, _ = request("POST", feed + "/subscribe", 200, headers=authorized, data={})
    scoped = {"Authorization": "Bearer " + ticket["token"], "Origin": origin}
    events = feed + "/events?cursor=" + ticket["cursor"]
    request("GET", events, 401, headers=session)
    request("GET", card_path, 401, headers=scoped)
    assert request("GET", events, 200, headers=scoped)[0]["items"] == []
    shop = build_opener(ProxyHandler({}), HTTPCookieProcessor(CookieJar()))
    assert "Письмо отправлено" in shop_form(shop, "/register", {"email": created["email_alias"]["address"]})
    for _ in range(35):
        page, _ = request("GET", events, 200, headers=scoped)
        if page["items"]:
            break
        time.sleep(0.35)
    letter, = page["items"]
    assert letter["identity_label"] == new_card["label"] and "body_text" not in letter
    code = request("GET", feed + "/code/" + letter["id"], 200, headers=scoped)[0]["verification_code"]
    assert code == letter["verification_code"] and "Регистрация подтверждена" in shop_form(shop, "/confirm", {"code": code})
    assert request("GET", "/api/v1/messages/" + letter["id"], 200, headers=session)[0]["read"] is False
    assert request("GET", feed + "/events?cursor=" + page["cursor"], 200, headers=scoped)[0]["items"] == []
    request("POST", feed + "/unsubscribe", 200, headers=scoped, data={})
    request("GET", events, 401, headers=scoped)
    request("POST", "/api/v1/auth/logout", 200, headers=authorized, data={})
    request("GET", card_path, 401, headers=session)
    print("PASS TLS, website and app registration, password save/update/retry, mail notifications, SMTP and sign-out")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--ip", type=ipaddress.IPv4Address, required=True)
    cli.add_argument("--port", type=int, default=8443)
    args = cli.parse_args()
    check(str(args.ip), args.port)
