import smtplib
import socket
import re
import threading
import time
import importlib.util
import ssl
from pathlib import Path
from contextlib import contextmanager
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser

import httpx
import pytest
import uvicorn
from aiosmtpd.controller import Controller
from aiosmtpd.smtp import AuthResult
from fastapi import HTTPException
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.core import ALIAS_DOMAIN, PUBLIC_URL, digest, now, seal, uid
from app import mail_submission
from app.db import Base, get_db
from app.mail_ingress import Handler, build_controller
from app.mail_mime import parse_mime
from app.mail_models import MailSpool
from app.mail_service import accept_envelope, materialize, mvalue, queue_reply
from app.models import Block, Delivery, Identity, Message, User
from app.worker import cycle, smtp_submit, submit_one

OWNER = "reader@private.test"
SHOP = "orders@bookshop.test"
ALIAS = f"dcd5f5v3q2ru6hbc@{ALIAS_DOMAIN}"


@pytest.fixture
def local_sessions(tmp_path):
    engine = create_engine(f"sqlite:///{(tmp_path / 'mail.db').as_posix()}")
    sessions = sessionmaker(bind=engine, expire_on_commit=False)
    Base.metadata.create_all(engine)
    yield sessions
    engine.dispose()


@pytest.fixture
def box(local_sessions):
    sessions = local_sessions
    user_id, identity_id = uid(), uid()
    with sessions.begin() as db:
        db.add(User(id=user_id, email=seal(OWNER, f"user:{user_id}:email"), email_digest=digest(OWNER),
                    password_hash="fixture", verified_at=now(),
                    forwarding=seal(OWNER, f"user:{user_id}:forwarding")))
        db.flush()
        db.add(Identity(id=identity_id, user_id=user_id, label="Книги", address=ALIAS, forwarding_enabled=True))
    return sessions, user_id, identity_id


def sample(body="Заказ собран"):
    mail = EmailMessage()
    mail["From"] = SHOP
    mail["To"] = ALIAS
    mail["Subject"] = "Заказ 123"
    mail["Message-ID"] = "<local-shop-123@bookshop.test>"
    mail.set_content(body)
    return mail


def accept_and_read(sessions, message):
    with sessions() as db:
        spool_id = accept_envelope(db, [ALIAS], message.as_bytes(), SHOP)
    with sessions() as db:
        assert materialize(db, spool_id)
        assert not materialize(db, spool_id)
        return db.scalar(select(Message).where(Message.direction == "in").order_by(Message.created_at.desc()))


@contextmanager
def listener(handler, inbound=False, tls_context=None, **options):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    controller = build_controller(handler, "127.0.0.1", port) if inbound else Controller(
        handler, hostname="127.0.0.1", server_hostname="sink.twin.test", port=port, tls_context=tls_context, **options)
    controller.start()
    try:
        yield port
    finally:
        controller.stop()


class Capture:
    def __init__(self):
        self.messages = []

    async def handle_DATA(self, server, session, envelope):
        self.messages.append((envelope.mail_from, list(envelope.rcpt_tos), envelope.original_content))
        return "250 2.0.0 Stored"

    def last(self, recipient):
        envelope, recipients, raw = self.messages[-1]
        assert recipients == [recipient]
        return BytesParser(policy=policy.default).parsebytes(raw)


@pytest.fixture
def local_pki(tmp_path):
    fixture = Path(__file__).resolve().parents[2] / "infra" / "staging" / "create_cert.py"
    spec = importlib.util.spec_from_file_location("stage_certificate", fixture)
    certificate = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(certificate)
    ca, server = tmp_path / "ca", tmp_path / "server"
    certificate.create(ca, server, host="localhost")
    wrong_ca = tmp_path / "other-ca"
    certificate.create(wrong_ca, tmp_path / "other-server")
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(server / "mailpit.pem", server / "mailpit.key")
    return ca / "ca.pem", wrong_ca / "ca.pem", context


def test_staging_tls_requires_certified_sink(local_pki, monkeypatch):
    ca, wrong_ca, context = local_pki
    capture = Capture()
    payload = (ALIAS, SHOP, sample())
    monkeypatch.setenv("UKRYTIE_SMTP_MODE", "stage-tls")
    monkeypatch.setenv("UKRYTIE_SMTP_HOST", "localhost")
    with listener(capture, tls_context=context) as sink:
        monkeypatch.setenv("UKRYTIE_SMTP_PORT", str(sink))
        monkeypatch.setenv("UKRYTIE_SMTP_CA", str(wrong_ca))
        assert smtp_submit(payload)[0] == "deferred" and not capture.messages
        monkeypatch.setenv("UKRYTIE_SMTP_CA", str(ca))
        monkeypatch.setenv("UKRYTIE_SMTP_HOST", "127.0.0.1")
        assert smtp_submit(payload)[0] == "deferred" and not capture.messages
        monkeypatch.setenv("UKRYTIE_SMTP_HOST", "localhost")
        assert smtp_submit(payload)[0] == "accepted_by_provider" and len(capture.messages) == 1
    with listener(capture) as plaintext:
        monkeypatch.setenv("UKRYTIE_SMTP_PORT", str(plaintext))
        assert smtp_submit(payload)[0] == "deferred" and len(capture.messages) == 1


def test_provider_requires_approval_endpoint_tls_and_auth(local_pki, tmp_path, monkeypatch):
    ca, wrong_ca, context = local_pki
    capture = Capture()
    auth_tls = []

    def authenticate(server, session, envelope, mechanism, credential):
        auth_tls.append(bool(session.ssl))
        valid = session.ssl and credential.login == b"fixture" and credential.password == b"fixture-secret"
        return AuthResult(success=bool(valid), handled=False)

    monkeypatch.setattr(mail_submission, "PRODUCTION", True)
    monkeypatch.setattr(mail_submission, "ALIAS_DOMAIN", "aliases.example.org")
    monkeypatch.setenv("UKRYTIE_SMTP_MODE", "provider")
    monkeypatch.delenv("UKRYTIE_SMTP_PROVIDER_APPROVED", raising=False)
    monkeypatch.delenv("UKRYTIE_SMTP_PASSWORD", raising=False)
    monkeypatch.delenv("UKRYTIE_SMTP_PASSWORD_FILE", raising=False)
    monkeypatch.setenv("UKRYTIE_SMTP_HOST", "localhost")
    monkeypatch.setenv("UKRYTIE_SMTP_CA", str(ca))
    monkeypatch.setenv("UKRYTIE_SMTP_USERNAME", "fixture")
    account = "one@aliases.example.org"
    envelope_sender = "b-token@bounce.aliases.example.org"
    mail = sample()
    mail.replace_header("From", account)
    mail.replace_header("To", SHOP)
    payload = (envelope_sender, SHOP, mail)
    with listener(capture, tls_context=context, authenticator=authenticate, auth_required=True) as sink:
        monkeypatch.setenv("UKRYTIE_SMTP_PORT", str(sink))
        monkeypatch.setenv("UKRYTIE_SMTP_ALLOWED_ENDPOINT", f"localhost:{sink}")
        assert smtp_submit(payload) == ("failed", False)
        monkeypatch.setenv("UKRYTIE_SMTP_PROVIDER_APPROVED", "1")
        assert smtp_submit(payload) == ("failed", False)
        secret = tmp_path / "smtp-secret"
        secret.write_text("fixture-secret\n", encoding="ascii")
        monkeypatch.setenv("UKRYTIE_SMTP_PASSWORD_FILE", str(secret))
        monkeypatch.setenv("UKRYTIE_SMTP_ALLOWED_ENDPOINT", f"other.invalid:{sink}")
        assert smtp_submit(payload) == ("failed", False)
        monkeypatch.setenv("UKRYTIE_SMTP_ALLOWED_ENDPOINT", f"localhost:{sink}")
        monkeypatch.setenv("UKRYTIE_SMTP_CA", str(wrong_ca))
        assert smtp_submit(payload)[0] == "deferred" and auth_tls == [] and not capture.messages
        monkeypatch.setenv("UKRYTIE_SMTP_CA", str(ca))
        assert smtp_submit(payload) == ("accepted_by_provider", False)
        assert auth_tls == [True] and len(capture.messages) == 1
        secret.write_text("wrong", encoding="ascii")
        assert smtp_submit(payload) == ("failed", False) and len(capture.messages) == 1
        assert all(auth_tls)
    with listener(capture) as plaintext:
        monkeypatch.setenv("UKRYTIE_SMTP_PORT", str(plaintext))
        monkeypatch.setenv("UKRYTIE_SMTP_ALLOWED_ENDPOINT", f"localhost:{plaintext}")
        assert smtp_submit(payload)[0] == "deferred" and len(capture.messages) == 1


@contextmanager
def api_listener(sessions):
    from app.main import app

    def database():
        with sessions() as db:
            yield db

    previous = app.dependency_overrides.get(get_db)
    app.dependency_overrides[get_db] = database
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        sock.listen()
        server = uvicorn.Server(uvicorn.Config(app, lifespan="off", access_log=False, log_level="error",
                                              ws="none", loop="asyncio"))
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        try:
            thread.start()
            deadline = time.monotonic() + 10
            while not server.started and time.monotonic() < deadline and thread.is_alive():
                time.sleep(0.02)
            assert server.started
            yield f"http://127.0.0.1:{sock.getsockname()[1]}/api/v1/"
        finally:
            server.should_exit = True
            thread.join(10)
            if previous is None:
                app.dependency_overrides.pop(get_db, None)
            else:
                app.dependency_overrides[get_db] = previous


def test_full_api_smtp_workflow(local_sessions, monkeypatch):
    """Two accounts, real HTTP sessions, confirmation mail, forwarding and alias reply over TCP."""
    sessions, capture = local_sessions, Capture()
    with api_listener(sessions) as api, listener(Handler(sessions), inbound=True) as ingress, listener(capture) as sink:
        monkeypatch.setenv("UKRYTIE_SMTP_HOST", "127.0.0.1")
        monkeypatch.setenv("UKRYTIE_SMTP_PORT", str(sink))
        http_args = {"base_url": api, "headers": {"Origin": PUBLIC_URL}, "trust_env": False, "timeout": 5}
        with httpx.Client(**http_args) as client, httpx.Client(**http_args) as second:
            def confirm(client, recipient, path):
                assert submit_one(sessions)
                mail = capture.last(recipient)
                assert mail.get_content_type() == "multipart/alternative"
                token = re.search(r"#token=([A-Za-z0-9_-]+)", mail.get_body(("plain",)).get_content()).group(1)
                assert f'#token={token}"' in mail.get_body(("html",)).get_content()
                client.post(path, json={"token": token}).raise_for_status()

            def register(client, address):
                credentials = {"email": address, "password": "local-smoke-passphrase"}
                assert client.post("auth/register", json={**credentials, "adult_consent": True}).status_code == 202
                confirm(client, address, "auth/verify-email")
                login = client.post("auth/login", json=credentials)
                login.raise_for_status()
                client.headers["X-CSRF-Token"] = login.json()["csrf_token"]
                return login.json()["id"]

            owner_id = register(client, OWNER)
            register(second, "second@private.test")
            client.post("me/forwarding", json={"email": OWNER}).raise_for_status()
            confirm(client, OWNER, "me/forwarding/confirm")
            response = client.post("identities", json={"label": "Книжный магазин", "forwarding_enabled": True})
            assert response.status_code == 201
            identity = response.json()
            alias = identity["email_alias"]["address"]
            original = sample("Заказ для сквозной проверки")
            original.replace_header("To", alias)
            with smtplib.SMTP("127.0.0.1", ingress, timeout=5, local_hostname="bookshop.test") as smtp:
                assert smtp.send_message(original) == {}
            assert cycle(sessions)
            forwarded = capture.last(OWNER)
            assert "Ответить безопасно" in forwarded.get_content()
            items = client.get("messages").raise_for_status().json()["items"]
            assert len(items) == 1
            message = items[0]
            assert message["body_text"] == "Заказ для сквозной проверки"
            assert second.get("messages").raise_for_status().json()["items"] == []
            assert second.get(f"messages/{message['id']}").status_code == 404
            path = f"conversations/{message['conversation_id']}/replies"
            reply = {"reply_to_message_id": message["id"], "body_text": "Заберу сегодня."}
            headers = {"Idempotency-Key": "checkout-confirmation"}
            assert second.post(path, json=reply, headers=headers).status_code == 404
            sent = client.post(path, json=reply, headers=headers)
            assert sent.status_code == 202
            assert submit_one(sessions)
            outgoing = capture.last(SHOP)
            assert outgoing.get_content().strip() == reply["body_text"]
            assert outgoing["From"] == alias and outgoing["Reply-To"] == alias
            external_mime = outgoing.as_bytes()
            assert OWNER.encode() not in external_mime and owner_id.encode() not in external_mime
            delivery = client.get("deliveries/" + sent.json()["delivery_id"]).raise_for_status().json()
            assert delivery["state"] == "accepted_by_provider"
            # A normal mail-client reply to the forwarded copy can only prompt the verified owner.
            help_note = EmailMessage()
            help_note["From"] = "stranger@private.test"
            help_note["To"] = str(forwarded["Reply-To"])
            help_note["In-Reply-To"] = str(forwarded["Message-ID"])
            help_note.set_content("Личная заметка. Не пересылать.")
            with smtplib.SMTP("127.0.0.1", ingress, timeout=5, local_hostname="bookshop.test") as smtp:
                assert smtp.send_message(help_note) == {}
                assert smtp.send_message(help_note) == {}
            assert submit_one(sessions)
            hint = capture.last(OWNER)
            assert "Как ответить" in str(hint["Subject"])
            assert "Ответьте с маски" in hint.get_body(("html",)).get_content()
            assert "Личная заметка" not in hint.get_body(("plain",)).get_content()
            assert not submit_one(sessions)
            path = f"identities/{identity['id']}/email-settings"
            client.patch(path, json={"state": "disabled", "version": identity["version"]}).raise_for_status()
            with smtplib.SMTP("127.0.0.1", ingress, timeout=5, local_hostname="bookshop.test") as smtp:
                with pytest.raises(smtplib.SMTPRecipientsRefused) as exc:
                    smtp.send_message(original)
                assert exc.value.recipients[alias][0] == 550


def test_smtp_round_trip_over_loopback(box, monkeypatch):
    sessions, owner_id, identity_id = box
    capture = Capture()
    with listener(Handler(sessions), inbound=True) as ingress, listener(capture) as sink:
        monkeypatch.setenv("UKRYTIE_SMTP_HOST", "127.0.0.1")
        monkeypatch.setenv("UKRYTIE_SMTP_PORT", str(sink))
        with smtplib.SMTP("127.0.0.1", ingress, timeout=5, local_hostname="client.test") as client:
            assert client.send_message(sample()) == {}
            with pytest.raises(smtplib.SMTPRecipientsRefused):
                client.send_message(sample(), to_addrs=["unknown@elsewhere.test"])
        with sessions() as db:
            raw = db.scalar(select(MailSpool))
            assert raw and OWNER not in raw.encrypted_envelope and SHOP not in raw.encrypted_mime
        assert cycle(sessions)
        assert len(capture.messages) == 1
        forward = BytesParser(policy=policy.default).parsebytes(capture.messages[0][2])
        assert forward["To"] == OWNER
        assert str(forward["Reply-To"]).startswith("reply-help@")
        assert "Ответить безопасно" in forward.get_content()
        with sessions() as db:
            item = db.scalar(select(Message).where(Message.direction == "in"))
            assert item.safe_reply and mvalue(item, "body_text") == "Заказ собран"
            first = queue_reply(db, owner_id, item.id, "Спасибо!", "local-request")
            repeated = queue_reply(db, owner_id, item.id, "Спасибо!", "local-request")
            assert repeated == first
            with pytest.raises(HTTPException) as exc:
                queue_reply(db, owner_id, item.id, "Другой текст", "local-request")
            assert exc.value.status_code == 409
        assert submit_one(sessions)
        envelope, recipients, raw = capture.messages[1]
        reply = BytesParser(policy=policy.default).parsebytes(raw)
        assert envelope.endswith(f"@bounce.{ALIAS_DOMAIN}") and recipients == [SHOP]
        assert reply["From"] == ALIAS and reply["Reply-To"] == ALIAS and reply["To"] == SHOP
        assert reply.get_content().strip() == "Спасибо!"
        assert OWNER.encode() not in raw and owner_id.encode() not in raw and identity_id.encode() not in raw
        with sessions.begin() as db:
            assert db.get(Delivery, first["delivery_id"]).state == "accepted_by_provider"
            db.get(Identity, identity_id).state = "disabled"
        with smtplib.SMTP("127.0.0.1", ingress, timeout=5, local_hostname="client.test") as client:
            with pytest.raises(smtplib.SMTPRecipientsRefused) as exc:
                client.send_message(sample())
            assert exc.value.recipients[ALIAS][0] == 550


def test_quarantine_and_source_controls(box):
    sessions, owner_id, identity_id = box
    attachment = sample()
    attachment.add_attachment(b"local sample", maintype="text", subtype="plain", filename="sample.txt")
    item = accept_and_read(sessions, attachment)
    assert item.state == "quarantine" and not item.safe_reply
    with sessions() as db:
        assert not db.scalar(select(Delivery))
        with pytest.raises(HTTPException) as exc:
            queue_reply(db, owner_id, item.id, "Ответ", "blocked-reply")
        assert exc.value.status_code == 409
    html = EmailMessage()
    html["From"] = SHOP
    html["Reply-To"] = "office@different.test"
    html.set_content("<p>Здравствуйте</p><img src='https://invalid.test/x'><script>hidden()</script>", subtype="html")
    parsed = parse_mime(html.as_bytes())
    assert parsed.body == "Здравствуйте" and not parsed.can_reply


def test_changed_state_before_submission(box):
    sessions, owner_id, identity_id = box
    with sessions() as db:
        spool = accept_envelope(db, [ALIAS], sample().as_bytes(), SHOP)
    with sessions.begin() as db:
        db.get(Identity, identity_id).state = "disabled"
    with sessions() as db:
        assert materialize(db, spool)
        assert db.scalar(select(Message)).state == "inbox"
        assert not db.scalar(select(Delivery))
    with sessions.begin() as db:
        db.get(Identity, identity_id).state = "active"
    with sessions() as db:
        item = db.scalar(select(Message))
        with pytest.raises(HTTPException) as exc:
            queue_reply(db, owner_id, item.id, OWNER, "private-check")
        assert exc.value.detail["code"] == "private_contact"
        reply = queue_reply(db, owner_id, item.id, "Ответ", "valid-key")
    with sessions.begin() as db:
        block_id = uid()
        db.add(Block(id=block_id, identity_id=identity_id, sender_digest=digest(SHOP),
                     sender=seal(SHOP, f"block:{block_id}:sender")))
    assert submit_one(sessions, lambda _: pytest.fail("Отправка после блока"))
    with sessions() as db:
        assert db.get(Delivery, reply["delivery_id"]).state == "cancelled"


def test_temporary_and_ambiguous_submission(box):
    sessions, owner_id, identity_id = box
    accept_and_read(sessions, sample())
    assert submit_one(sessions, lambda _: ("deferred", False))
    assert not submit_one(sessions, lambda _: pytest.fail("Слишком ранний повтор"))
    with sessions.begin() as db:
        job = db.scalar(select(Delivery))
        job.next_attempt_at = now()
    assert submit_one(sessions, lambda _: ("unknown_after_submit", False))
    assert not submit_one(sessions, lambda _: pytest.fail("Неоднозначная отправка повторена"))
    with sessions() as db:
        assert db.scalar(select(Delivery)).state == "unknown_after_submit"


def delivery_report(recipient, action="failed", status="5.1.1"):
    raw = (
        "From: Mail Delivery System <postmaster@recipient.test>\n"
        "Subject: Delivery status notification\n"
        "MIME-Version: 1.0\n"
        "Content-Type: multipart/report; report-type=delivery-status; boundary=report\n\n"
        "--report\nContent-Type: text/plain\n\nUndelivered mail\n"
        "--report\nContent-Type: message/delivery-status\n\n"
        "Reporting-MTA: dns; mx.recipient.test\n\n"
        f"Final-Recipient: rfc822; {recipient}\nAction: {action}\nStatus: {status}\n\n"
        "--report--\n"
    )
    return raw.replace("\n", "\r\n").encode("ascii")


def test_direct_return_path_is_opaque_and_scoped(box, monkeypatch):
    from app.mail_returns import return_hash

    sessions, owner, identity = box
    monkeypatch.setenv("UKRYTIE_DIRECT_MAIL", "1")
    with sessions.begin() as db:
        db.get(Identity, identity).forwarding_enabled = False
    source = accept_and_read(sessions, sample())
    with sessions() as db:
        result = queue_reply(db, owner, source.id, "Спасибо!", "reply-for-dsn")
    sent = []

    def accept(payload):
        sent.append(payload)
        return "accepted_by_provider", False

    assert submit_one(sessions, accept)
    address = sent[0][0]
    job_id = result["delivery_id"]
    assert owner not in address and job_id not in address
    with sessions() as db:
        assert db.get(Delivery, job_id).return_hash == return_hash(address)
    with listener(Handler(sessions), inbound=True) as port:
        with smtplib.SMTP("127.0.0.1", port, timeout=5, local_hostname="mx.recipient.test") as smtp:
            report = delivery_report(SHOP)
            for sender, target in [(SHOP, address), ("", f"b-{'a' * 32}@bounce.{ALIAS_DOMAIN}")]:
                with pytest.raises(smtplib.SMTPRecipientsRefused):
                    smtp.sendmail(sender, target, report)
            for invalid in [delivery_report(OWNER), delivery_report(SHOP, "delayed", "4.2.0"),
                            delivery_report(SHOP, "failed", "4.2.0"), b"Subject: failed\r\n\r\n5.1.1",
                            report.replace(b"Action:", b"Action: delivered\r\nAction:")]:
                assert smtp.sendmail("", address, invalid) == {}
            with sessions() as db:
                assert db.get(Delivery, job_id).state == "accepted_by_provider"
            assert smtp.sendmail("", address, report) == {}
            with pytest.raises(smtplib.SMTPRecipientsRefused):
                smtp.sendmail("", address, report)
    with sessions() as db:
        job = db.get(Delivery, job_id)
        assert job.state == "bounced" and db.get(Message, job.message_id).state == "bounced"
        assert not db.scalar(select(MailSpool))
        assert len(db.scalars(select(Message)).all()) == 2


def test_return_cannot_race_a_successful_submit(box, monkeypatch):
    sessions, _, _ = box
    monkeypatch.setenv("UKRYTIE_DIRECT_MAIL", "1")
    accept_and_read(sessions, sample())

    def immediate_return(payload):
        sender, target, _ = payload
        Handler(sessions).store([sender], delivery_report(target), "", "", "")
        return "accepted_by_provider", False

    assert submit_one(sessions, immediate_return)
    with sessions() as db:
        job = db.scalar(select(Delivery))
        assert job.kind == "forward" and job.state == "bounced"
