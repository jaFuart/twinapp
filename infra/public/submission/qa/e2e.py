"""Offline test of the actual public stack with a private receiving server."""
import http.cookiejar
import json
import queue
import re
import secrets
import shlex
import smtplib
import ssl
import time
import urllib.error
import urllib.request
from email.message import EmailMessage
from email.parser import BytesParser
from email.policy import SMTP
from email.utils import formatdate, make_msgid
from pathlib import Path

import dkim
from aiosmtpd.controller import Controller


BASE = "https://app.qa.example.org"
MX = "mx.qa.example.org"
INBOX = queue.Queue()
SALT = secrets.token_hex(5)
OWNER = SALT + "@recipient.example.org"
SHOP = "shop@recipient.example.org"
CTX = ssl.create_default_context(cafile="/qa-ca/ca.pem")
CLIENT = urllib.request.build_opener(urllib.request.HTTPSHandler(context=CTX),
                                     urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
HEADERS = {"Origin": BASE, "Content-Type": "application/json", "User-Agent": "Twin-QA"}


class Sink:
    async def handle_DATA(self, server, session, envelope):
        assert session.ssl and len(envelope.rcpt_tos) == 1
        INBOX.put((envelope.mail_from, envelope.rcpt_tos[0], envelope.original_content))
        return "250 2.0.0 OK"


def api(path, body=None, method=None, status=200):
    data = json.dumps(body).encode() if body is not None else None
    headers = dict(HEADERS, **{"Idempotency-Key": secrets.token_hex(12)})
    request = urllib.request.Request(BASE + "/api/v1/" + path, data=data, method=method, headers=headers)
    try:
        with CLIENT.open(request, timeout=16) as response:
            assert response.status == status, (path, response.status)
            return json.load(response)
    except urllib.error.HTTPError as error:
        assert error.code == status, (path, error.code, status)
        return None


def mx():
    # Postfix can advertise STARTTLS before its TLS service accepts handshakes.
    # Retry only the initial connection, never a message or a certificate failure.
    deadline = time.monotonic() + 25
    while True:
        client = None
        try:
            client = smtplib.SMTP(MX, 25, local_hostname="mx.recipient.example.org", timeout=10)
            client.ehlo()
            assert client.has_extn("starttls") and not client.has_extn("auth")
            client.starttls(context=CTX)
            assert client.ehlo()[0] == 250
            return client
        except (ConnectionRefusedError, smtplib.SMTPResponseException) as exc:
            if client:
                client.close()
            if time.monotonic() >= deadline or getattr(exc, "smtp_code", 454) != 454:
                raise
            time.sleep(1)
        except Exception:
            if client:
                client.close()
            raise


def receive(target):
    def lookup(name, timeout=5):
        assert name.rstrip(b".") == b"twin1._domainkey.qa.example.org"
        line = next(s for s in Path("/qa/dns.txt").read_text().splitlines() if "_domainkey" in s)
        return "".join(shlex.split(line)[4:]).encode()

    address, to, raw = INBOX.get(timeout=26)
    assert re.fullmatch(r"b-[a-f0-9]{32}@bounce\.qa\.example\.org", address) and to == target
    assert dkim.verify(raw, dnsfunc=lookup)
    return address, BytesParser(policy=SMTP).parsebytes(raw)


def confirm(path):
    address, msg = receive(OWNER)
    assert msg["From"].addresses[0].addr_spec == "service@notify.qa.example.org"
    assert msg.get_content_type() == "multipart/alternative"
    token = re.search(r"#token=([A-Za-z0-9_-]+)", msg.get_body(("plain",)).get_content()).group(1)
    assert f'#token={token}"' in msg.get_body(("html",)).get_content()
    api(path, {"token": token})
    return address


def test():
    assert api("auth/methods") == {"email": True, "invitation": False}
    print("Public registration advertised")
    creds = {"email": OWNER, "password": secrets.token_urlsafe(27)}
    api("auth/register", {**creds, "email": "local@qa.example.org", "adult_consent": True}, status=422)
    api("auth/register", {**creds, "adult_consent": True}, status=202)
    api("auth/login", creds, status=403)
    bounce = confirm("auth/verify-email")
    HEADERS["X-CSRF-Token"] = api("auth/login", creds)["csrf_token"]
    print("HTTPS registration, signed confirmation, verified login")
    api("me/forwarding", {"email": OWNER}, status=202)
    confirm("me/forwarding/confirm")
    card = api("identities", {"label": "Temporary mail test", "forwarding_enabled": True}, status=201)
    address = card["email_alias"]["address"]
    assert address.endswith("@qa.example.org") and card["email_alias"]["forwarding_effective"]
    with mx() as c:
        for sender, dest, expected in [(SHOP, "unknown@qa.example.org", 5), (SHOP, OWNER, 5),
                                       ("", "b-" + "0"*32 + "@bounce.qa.example.org", 5),
                                       (SHOP, bounce, 5), ("", bounce, 2)]:
            assert c.mail(sender)[0] == 250
            code = c.rcpt(dest)[0]
            assert code // 100 == expected, ("rcpt", bool(sender), dest.split("@")[1], code)
            c.rset()
        print("TLS, no relay, unknown aliases and encoded return address controls passed")
        otp = "00" + str(1000 + secrets.randbelow(9000))
        m = EmailMessage(policy=SMTP)
        m["From"], m["To"] = SHOP, address
        m["Date"], m["Message-ID"] = formatdate(usegmt=True), make_msgid(domain="recipient.example.org")
        m["Subject"] = "\u041f\u043e\u0434\u0442\u0432\u0435\u0440\u0434\u0438\u0442\u0435 \u043f\u043e\u0447\u0442\u0443"
        m.set_content("<html><body><p>\u041a\u043e\u0434 \u043f\u043e\u0434\u0442\u0432\u0435\u0440\u0436\u0434\u0435\u043d\u0438\u044f: <b>" + otp + "</b></p></body></html>", subtype="html", charset="utf-8", cte="base64")
        assert c.send_message(m) == {}
    for _ in range(25):
        rows = api("messages")["items"]
        if rows:
            break
        time.sleep(1)
    assert len(rows) == 1
    msg = api("messages/" + rows[0]["id"])
    assert msg["state"] == "inbox" and msg["verification_code"] == otp, msg["state"]
    assert msg["identity_id"] == card["id"]
    print("Postfix, scanner, private inbox and Russian HTML verification code passed")
    _, forwarded = receive(OWNER)
    assert otp in forwarded.get_content() and forwarded["Reply-To"] == "reply-help@notify.qa.example.org"
    assert msg["safe_reply"], "source not eligible for replies"
    reply = api("conversations/" + msg["conversation_id"] + "/replies",
                {"reply_to_message_id": msg["id"], "body_text": "Thank you"}, status=202)
    reverse, response = receive(SHOP)
    assert response["From"] == address and response["Reply-To"] == address
    assert OWNER.encode() not in response.as_bytes() and "Thank you" in response.get_content()
    print("Forwarding and masked reply signed, owner address not disclosed")
    report = (
        "From: Mail Delivery System <postmaster@recipient.example.org>\n"
        "To: " + reverse + "\nDate: " + formatdate(usegmt=True) + "\n"
        "Message-ID: " + make_msgid(domain="recipient.example.org") + "\n"
        "Subject: Delivery status notification\nMIME-Version: 1.0\n"
        "Content-Type: multipart/report; report-type=delivery-status; boundary=report\n\n"
        "--report\nContent-Type: text/plain\n\nUndelivered mail\n"
        "--report\nContent-Type: message/delivery-status\n\n"
        "Reporting-MTA: dns; mx.recipient.example.org\n\n"
        f"Final-Recipient: rfc822; {SHOP}\nAction: failed\nStatus: 5.1.1\n\n"
        "--report--\n"
    )
    with mx() as c:
        assert not c.sendmail("", reverse, report)
    for _ in range(18):
        state = api("deliveries/" + reply["delivery_id"])["state"]
        if state == "bounced":
            break
        time.sleep(1)
    assert state == "bounced", state
    assert len(api("messages")["items"]) == 2
    print("Return notification correlated with reply without storing report content")
    fresh = api("identities/" + card["id"])
    api("identities/" + card["id"] + "/email-settings", {"version": fresh["version"], "state": "disabled"}, "PATCH")
    with mx() as c:
        assert c.mail(SHOP)[0] == 250
        assert c.rcpt(address)[0] == 550
    print("Disabled alias rejected; end-to-end passed")


if __name__ == "__main__":
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain("/collector-tls/fullchain.pem", "/collector-tls/privkey.pem")
    receiver = Controller(Sink(), hostname="0.0.0.0", port=2526, require_starttls=True, tls_context=context)
    receiver.start()
    try:
        test()
    finally:
        receiver.stop()
