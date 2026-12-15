from email import policy
from email.message import EmailMessage

import pytest
from sqlalchemy import select

from app import mail_service, registration_code
from app.core import now
from app.extension_credentials import DEMO_ORIGIN
from app.mail_models import MailReceipt
from app.models import Identity, Message
from vault_client import enable, box
from test_extension import pair
from test_extension_credentials import SITE, call, unlock
from test_extension_registration import register
from test_platform import API, PASSWORD, account, station


def vault_owner(station, email):
    owner = account(station, email)
    owner.post(API + "/auth/step-up", json={"password": PASSWORD}).raise_for_status()
    enable(owner)
    return owner


def deliver(factory, address, body="Verification code: 001234", subject="Verify your email",
            sender="verify@shop.example", envelope=None, queue=False, reason=""):
    mail = EmailMessage()
    mail["To"], mail["From"], mail["Subject"] = address, sender, subject
    mail["Date"] = "Wed, 01 Jan 2003 00:00:00 +0000"
    mail["Reply-To"] = "orders@shop.example"
    mail["Authentication-Results"] = "untrusted.example; dmarc=pass header.from=shop.example"
    mail.set_content(body)
    with factory() as db:
        spool = mail_service.accept_envelope(db, [address], mail.as_bytes(policy=policy.SMTP),
                                             sender if envelope is None else envelope, scan_reason=reason)
    if not queue:
        with factory() as db:
            assert mail_service.materialize(db, spool)
    return spool


def start(client, grant, card, origin=SITE):
    return call(client, "registration-code/start", grant, origin, identity_id=card["id"])


def lookup(client, grant, ticket, origin=SITE):
    return call(client, "registration-code", grant, origin, ticket=ticket)


def test_freshness_starts_at_intake_and_latest_resend_wins(station, monkeypatch):
    client = pair(vault_owner(station, "code-fresh@local.test"))
    grant = unlock(client).json()["grant"]
    card = register(client, grant).json()
    address = card["address"]
    tick = now() * registration_code.SECOND + 100
    monkeypatch.setattr(mail_service, "time_ns", lambda: tick)
    monkeypatch.setattr(registration_code, "time_ns", lambda: tick)
    old = deliver(station, address, queue=True)
    tick += 1
    started = start(client, grant, card)
    result = started.json()
    assert set(result) == {"ticket", "address", "expires_at"}
    assert result["address"] == address and result["expires_at"] == tick // registration_code.SECOND + 600
    assert started.headers["cache-control"] == "no-store"
    ticket = result["ticket"]
    with station() as db:
        assert mail_service.materialize(db, old)
    assert lookup(client, grant, ticket).json() == {"state": "waiting"}
    tick += 1
    deliver(station, address)
    current = lookup(client, grant, ticket)
    assert current.json() == {"state": "ready", "code": "001234"} and current.headers["cache-control"] == "no-store"
    tick += 1
    newer = deliver(station, address, body="Verification code: 000002", queue=True)
    assert lookup(client, grant, ticket).json() == {"state": "waiting"}
    with station() as db:
        assert mail_service.materialize(db, newer)
    assert lookup(client, grant, ticket).json() == {"state": "ready", "code": "000002"}
    tick += 1
    deliver(station, address, body="Verification code: 777777 or code: 333333")
    assert lookup(client, grant, ticket).json() == {"state": "unavailable"}
    with station() as db:
        assert all(not message.read for message in db.scalars(select(Message)))
    tick = result["expires_at"] * registration_code.SECOND
    assert lookup(client, grant, ticket).status_code == 410


def test_recipient_sender_envelope_and_folder(station):
    client = pair(vault_owner(station, "code-mail@local.test"))
    grant = unlock(client).json()["grant"]
    card = register(client, grant).json()
    ticket = start(client, grant, card).json()["ticket"]
    other_site = "https://other.example"
    other = register(client, unlock(client, other_site).json()["grant"], origin=other_site).json()
    deliver(station, other["address"])
    for sender in ("verify@example", "verify@sub.shop.example", "verify@shop.example.test", "orders@shop.test"):
        deliver(station, card["address"], sender=sender)
    for envelope in ("", "bounces@other.example"):
        deliver(station, card["address"], envelope=envelope)
    deliver(station, card["address"], reason="test_quarantine")
    assert lookup(client, grant, ticket).json() == {"state": "waiting"}
    spool = deliver(station, card["address"], envelope="bounces@shop.example")
    assert lookup(client, grant, ticket).json() == {"state": "ready", "code": "001234"}
    with station.begin() as db:
        receipt = db.scalar(select(MailReceipt).where(MailReceipt.spool_id == spool))
        receipt.envelope_from_aligned = None
        receipt.received_ns = None
    assert lookup(client, grant, ticket).json() == {"state": "waiting"}


def test_new_ticket_supersedes_older_attempt_even_at_same_clock_tick(station, monkeypatch):
    owner = vault_owner(station, "code-attempts@local.test")
    first, second = pair(owner), pair(owner)
    grant1, grant2 = unlock(first).json()["grant"], unlock(second).json()["grant"]
    card = register(first, grant1).json()
    tick = registration_code.time_ns()
    monkeypatch.setattr(registration_code, "time_ns", lambda: tick)
    old = start(first, grant1, card).json()["ticket"]
    current = start(second, grant2, card).json()["ticket"]
    assert old != current
    assert lookup(first, grant1, old).status_code == 410
    assert lookup(second, grant2, current).json() == {"state": "waiting"}


def test_demo_sender_and_registration_ticket_bindings(station):
    owner = vault_owner(station, "code-bound@local.test")
    client = pair(owner)
    grant = unlock(client, DEMO_ORIGIN).json()["grant"]
    card = register(client, grant, origin=DEMO_ORIGIN).json()
    ticket = start(client, grant, card, DEMO_ORIGIN).json()["ticket"]
    deliver(station, card["address"], sender="other@shop.test")
    assert lookup(client, grant, ticket, DEMO_ORIGIN).json() == {"state": "waiting"}
    deliver(station, card["address"], sender="orders@shop.test", subject="Регистрация в учебном магазине",
            body="Добро пожаловать!\nКод подтверждения: 000011\nВведите его в течение 10 минут.")
    assert lookup(client, grant, ticket, DEMO_ORIGIN).json() == {"state": "ready", "code": "000011"}
    assert lookup(client, grant, ticket).status_code == 403
    other_grant = unlock(client).json()["grant"]
    assert start(client, other_grant, card).status_code == 409
    assert lookup(client, other_grant, ticket).status_code == 410
    assert lookup(client, grant, ticket[:-1] + ("a" if ticket[-1] != "a" else "b"), DEMO_ORIGIN).status_code == 410
    assert call(client, "registration-code", grant, DEMO_ORIGIN, ticket=ticket, address=card["address"]).status_code == 422
    for other_client in (pair(owner), pair(account(station, "other-code@local.test"))):
        separate_grant = unlock(other_client, DEMO_ORIGIN).json()["grant"]
        assert lookup(other_client, separate_grant, ticket, DEMO_ORIGIN).status_code == 410
    owner.patch(API + "/identities/" + card["id"] + "/vault",
                json={"version": 1, "box": box(card["id"], 2, "changed")}).raise_for_status()
    assert lookup(client, grant, ticket, DEMO_ORIGIN).status_code == 409
    new_ticket = start(client, grant, card, DEMO_ORIGIN).json()["ticket"]
    with station.begin() as db:
        db.get(Identity, card["id"]).state = "disabled"
    assert lookup(client, grant, new_ticket, DEMO_ORIGIN).status_code == 409
    for installation in owner.get(API + "/me/extensions").json()["items"]:
        owner.delete(API + "/me/extensions/" + installation["id"]).raise_for_status()
    assert lookup(client, grant, new_ticket, DEMO_ORIGIN).status_code == 401


@pytest.mark.parametrize(("subject", "body", "expected"), [
    ("Подтвердите адрес электронной почты", "Ваш код: 0031", {"state": "ready", "code": "0031"}),
    ("Confirm your email address", "12345678 is your verification code.", {"state": "ready", "code": "12345678"}),
    ("Verify your email", "  012345\n", {"state": "ready", "code": "012345"}),
    ("Your receipt", "Order code: 123456", None),
    ("Registration", "Order number:\n12345", {"state": "unavailable"}),
    ("Регистрация завершена", "2026", {"state": "unavailable"}),
    ("Registration complete", "Your discount code: 1200", {"state": "unavailable"}),
    ("Verify your email", "Verification code: 123456789", {"state": "unavailable"}),
    ("Registration", "Code: Q12345", {"state": "unavailable"}),
    ("Registration", "Code: 123", {"state": "unavailable"}),
    ("Email verification code: 000011", "Your code is 222222", {"state": "unavailable"}),
    ("Email verification", "Your code is 123456 or 234567", {"state": "unavailable"}),
    ("Подтвердите почту", "Код авторизации: 123456", {"state": "unavailable"}),
    ("Регистрация", "Код для входа: 666666", {"state": "unavailable"}),
    ("Verify your email", "Your password reset code: 666666", {"state": "unavailable"}),
    ("Verify your email", "Your payment code: 666666", {"state": "unavailable"}),
    ("Verify your email", "2FA code: 666666", {"state": "unavailable"}),
])
def test_code_requires_unambiguous_registration_context(subject, body, expected):
    assert registration_code.registration_code(subject, body) == expected
