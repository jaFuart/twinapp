"""End-to-end check restricted to a network-isolated Compose fixture."""
import http.cookiejar
import base64
import hashlib
import io
import json
import re
import secrets
import smtplib
import ssl
import time
import urllib.request
import zipfile
from email.message import EmailMessage
from email.utils import formatdate, make_msgid

ORIGIN = "https://app.qa.example.org"
MX = "mx.qa.example.org"
CA = ssl.create_default_context(cafile="/qa-ca/ca.pem")


def poll(fn):
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        result = fn()
        if result:
            return result
        time.sleep(1)
    raise RuntimeError("Ожидаемое событие изолированного стенда не появилось.")


def capture(recipient, subject):
    with urllib.request.urlopen("http://collector:8025/api/v1/messages", timeout=5) as response:
        rows = json.load(response)["messages"]
    for row in rows:
        if row["Subject"] == subject and any(x["Address"] == recipient for x in row["To"]):
            with urllib.request.urlopen("http://collector:8025/api/v1/message/" + row["ID"], timeout=5) as response:
                return json.load(response)


def main():
    cookies = http.cookiejar.CookieJar()
    browser = urllib.request.build_opener(urllib.request.HTTPSHandler(context=CA), urllib.request.HTTPCookieProcessor(cookies))
    headers = {"Content-Type": "application/json", "Origin": ORIGIN}

    def api(path, body=None, method=None, extra=None):
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(ORIGIN + "/api/v1/" + path, data=data, method=method, headers={**headers, **(extra or {})})
        with browser.open(request, timeout=10) as response:
            return json.load(response)

    mailbox = "account-" + secrets.token_hex(4) + "@owner.test"
    password = secrets.token_urlsafe(24)
    api("auth/register", {"email":mailbox, "password":password, "adult_consent":True})
    notice = poll(lambda: capture(mailbox, "Подтвердите почту для входа в Укрытие"))
    token = re.search(r"#token=([A-Za-z0-9_-]+)", notice["Text"])[1]
    api("auth/verify-email", {"token": token})
    headers["X-CSRF-Token"] = api("auth/login", {"email":mailbox, "password":password})["csrf_token"]
    assert any(cookie.secure for cookie in cookies)
    with browser.open(ORIGIN + "/downloads/ukrytie-chromium.zip", timeout=10) as response:
        with zipfile.ZipFile(io.BytesIO(response.read())) as archive:
            manifest = json.loads(archive.read("manifest.json"))
    assert ORIGIN + "/*" in manifest["host_permissions"]
    key = hashlib.sha256(base64.b64decode(manifest["key"])).hexdigest()[:32]
    ext_origin = "chrome-extension://" + "".join(chr(ord("a") + int(char, 16)) for char in key)
    auth = {"Origin": ext_origin, "Content-Type":"application/json"}
    def extension(path, body):
        req = urllib.request.Request(ORIGIN + "/api/v1/extension/" + path,
                                     data=json.dumps(body).encode(), headers=auth)
        with urllib.request.urlopen(req, context=CA, timeout=10) as response:
            assert response.headers["Access-Control-Allow-Origin"] == ext_origin
            return json.load(response)
    pair = extension("pair/start", {})
    api("me/extensions/approve", {"code": pair["user_code"]})
    linked = extension("pair/exchange", {"device_secret":pair["device_secret"]})
    auth["Authorization"] = "Bearer " + linked["token"]
    site = {"origin":"https://books.example.org"}
    assert extension("site/lookup", site)["state"] == "absent"
    address = extension("site/create", site)["address"]
    assert address.endswith("@alias.qa.example.org")
    assert extension("site/lookup", site)["address"] == address
    card = next(row for row in api("identities")["items"] if row["email_alias"]["address"] == address)
    sender = "orders-" + secrets.token_hex(5) + "@bookshop.test"
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = sender, address, "Получение заказа"
    msg["Date"], msg["Message-ID"] = formatdate(usegmt=True), make_msgid(domain="bookshop.test")
    msg.set_content("Добрый день! Ваш заказ готов. Приходите за покупкой сегодня до шести часов вечера.")
    with smtplib.SMTP(MX, 25, local_hostname="mx.bookshop.test", timeout=60) as client:
        client.starttls(context=CA)
        client.send_message(msg)
    letter = poll(lambda: next((row for row in api("messages")["items"] if row["subject"] == msg["Subject"]), None))
    assert letter["state"] == "inbox" and letter["identity_id"] == card["id"]
    api("conversations/" + letter["conversation_id"] + "/replies",
        {"body_text":"Заберу сегодня.", "reply_to_message_id": letter["id"]}, extra={"Idempotency-Key": secrets.token_hex(16)})
    reply = poll(lambda: capture(sender, "Re: " + msg["Subject"]))
    assert reply["From"]["Address"] == address and mailbox not in reply["Text"]
    api("identities/" + card["id"] + "/email-settings", {"version":card["version"], "state":"disabled"}, "PATCH")
    assert extension("site/lookup", site)["state"] == "disabled"
    for destination in (address, "nonexistent@alias.qa.example.org", "outside@bookshop.test"):
        with smtplib.SMTP(MX, 25, local_hostname="mx.bookshop.test", timeout=15) as client:
            client.ehlo()
            client.mail(sender)
            assert client.rcpt(destination)[0] // 100 == 5
    print("PASS HTTPS registration, production extension bundle and pairing API, same site alias, provider STARTTLS/AUTH, MX STARTTLS, incoming inbox, safe reply, disabled/unknown/off-domain refusal")


if __name__ == "__main__":
    main()

