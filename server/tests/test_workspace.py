from email.message import EmailMessage

import pytest
from sqlalchemy import select

from app import phone_lab
from app.mail_service import accept_envelope, materialize
from app.models import Attachment, Message, Reminder
from test_platform import API, account, station, PASSWORD
from test_registration_code import deliver


@pytest.fixture
def members(station):
    owner = account(station, "me@personal.test")
    other = account(station, "second@personal.test")
    card = owner.post(API + "/identities", json={"label": "Магазин"}).json()
    return owner, other, card, f"{API}/identities/{card['id']}"


def test_organize_compare_and_swap_import_trash_and_restore(members):
    owner, other, card, url = members
    path = url + "/organizer"
    old = {"star": True, "category": "Поездки", "version": 0, "importing": True}
    assert other.patch(path, json=old).status_code == 404
    assert owner.patch(path, json=old, headers={"X-CSRF-Token": "invalid"}).status_code == 403
    mark = owner.patch(path, json=old).json()
    assert mark["organizer"] == {"version": 1, "star": True, "category": "Поездки", "folder": "active"}
    assert owner.patch(path, json={**old, "star": False}).json() == mark
    assert owner.patch(path, json={"folder": "trash", "version": 0}).status_code == 409
    assert owner.patch(path, json={"folder": "trash", "version": 1}).json()["email_alias"]["state"] == "disabled"
    assert owner.patch(url + "/email-settings", json={"state": "active", "version": 2}).status_code == 409
    restored = owner.patch(path, json={"folder": "active", "version": 2}).json()
    assert restored["email_alias"]["state"] == "disabled"
    assert owner.get(API + "/identities").json()["items"][0] == restored
    assert owner.patch(path, json={"category": "unexpected", "version": 3}).status_code == 422


def test_subscription_private_crud_validation_and_retirement(members, station):
    owner, other, card, url = members
    path = API + "/me/reminders"
    info = {"identity_id": card["id"], "name": "Ирис Плюс", "amount_minor": 12599,
            "first_date": "2028-02-29", "interval": "month", "card_name": "Запасная", "last4": "0123", "notice_days": 2, "active": True}
    for change in ({"first_date": "1999-01-02"}, {"first_date": "2027-02-29"}, {"amount_minor": 0}, {"amount_minor": 1.99},
                   {"last4": "0000111122223333"}, {"cvv": "123"}, {"name": "1111 2222 3333 4444"},
                   {"card_name": "Номер 4111-1111-1111-1111"}, {"card_name": "123"},
                   {"interval": "invalid"}, {"notice_days": 90}):
        assert owner.post(path, json={**info, **change}).status_code == 422
    assert other.post(path, json=info).status_code == 404
    headers = {"Idempotency-Key": "repeat-after-timeout"}
    result = owner.post(path, json=info, headers=headers)
    assert owner.post(path, json=info, headers=headers).json() == result.json()
    assert owner.post(path, json={**info, "amount_minor": 42}, headers=headers).status_code == 409
    assert result.status_code == 201
    schedule = result.json()
    with station() as db:
        assert "Ирис" not in db.get(Reminder, schedule["id"]).details
        assert "Запасная" not in db.get(Reminder, schedule["id"]).details
    assert schedule["card_name"] == "Запасная"
    assert owner.get(path).json() == {"items": [schedule]}
    assert other.get(path).json() == {"items": []}
    target = path + "/" + schedule["id"]
    patch = {**info, "version": 1, "active": False}
    assert other.patch(target, json=patch).status_code == 404
    assert owner.patch(target, json=patch).json()["active"] is False
    assert owner.patch(target, json=patch).status_code == 409
    assert owner.post(API + "/auth/step-up", json={"password": PASSWORD}).status_code == 200
    assert owner.request("DELETE", url + "/email-alias",
                         json={"address": card["email_alias"]["address"], "version": 1}).status_code == 200
    assert owner.get(path).json()["items"][0]["identity_id"] is None
    assert owner.post(url + "/organizer", json={"version": 0, "star": True}).status_code == 404
    assert other.request("DELETE", target, json={"version": 3}).status_code == 404
    assert owner.request("DELETE", target, json={"version": 3}).status_code == 200
    assert owner.get(path).json() == {"items": []}


def test_inbox_activity_scoped_to_owner_and_local_only(members, monkeypatch):
    owner, other, _, card_url = members
    path = card_url + "/phone-lab"
    state = owner.post(path).json()
    for action in ("receive_code", "receive_call", "miss"):
        state = owner.post(path + "/actions", json={"version": state["version"], "action": action}).json()
    activity = API + "/me/activity"
    events = owner.get(activity).json()["items"]
    assert [entry["kind"] for entry in events] == ["call", "sms"]
    assert events[0]["state"] == "missed" and events[1]["text"]
    assert other.get(activity).json()["items"] == []
    monkeypatch.setattr(phone_lab, "local_enabled", lambda: False)
    assert owner.get(activity).json()["items"] == []


def test_first_contact_then_silent_then_block_and_quarantine(members, station):
    owner, other, card, url = members
    sender = "shop@store.test"
    dest = card["email_alias"]["address"]
    assert owner.patch(url + "/email-settings", json={"screen_senders": True, "version": 1}).status_code == 200
    deliver(station, dest, sender=sender)
    msg = owner.get(API + "/messages").json()["items"][0]
    assert msg["state"] == "request" and not msg["safe_reply"]
    assert not owner.get(API + "/messages?inbox_summary=true").json()["items"]
    path = API + "/messages/" + msg["id"]
    assert owner.get(path).json()["verification_code"] is None
    assert other.post(path + "/decision", json={"action": "allow"}).status_code == 404
    assert owner.post(path + "/decision", json={"action": "silent"}).json()["state"] == "inbox"
    assert owner.post(path + "/decision", json={"action": "allow"}).status_code == 409
    deliver(station, dest, sender=sender)
    with station() as db:
        rows = list(db.scalars(select(Message)))
        assert len(rows) == 2 and all(r.inbox_sequence is None and r.state == "inbox" for r in rows)
    rules = url + "/senders"
    rule = owner.get(rules).json()["items"][0]
    assert rule["silent"] and rule["sender"] == sender
    assert other.delete(rules + "/" + rule["id"]).status_code == 404
    assert owner.post(rules, json={"sender": sender}).json()["silent"] is False
    assert owner.post(url + "/blocks", json={"sender": sender}).status_code == 201
    assert owner.get(rules).json()["items"] == []
    assert owner.post(rules, json={"sender": sender}).status_code == 409
    deliver(station, dest, sender=sender)
    held = next(m for m in owner.get(API + "/messages").json()["items"] if m["state"] == "quarantine")
    assert owner.post(API + "/messages/" + held["id"] + "/decision", json={"action": "once"}).status_code == 409


def with_attachment(station, card, name, mime, body, scan=lambda _: "", reason=""):
    mail = EmailMessage()
    mail["To"], mail["From"], mail["Subject"] = card["email_alias"]["address"], "sales@books.test", "Invoice"
    mail.set_content("Invoice attached")
    main, sub = mime.split("/")
    mail.add_attachment(body, maintype=main, subtype=sub, filename=name)
    with station() as db:
        spool = accept_envelope(db, [str(mail["To"])],
                                mail.as_bytes(), str(mail["From"]), scan_file=scan, scan_reason=reason)
        assert materialize(db, spool)


def test_attachment_download_permissions_and_deletion(members, station):
    owner, other, card, _ = members
    raw = b"%PDF-1.6\nreceipt\n%%EOF"
    with_attachment(station, card, "Чек 203.pdf", "application/pdf", raw)
    msg = owner.get(API + "/messages").json()["items"][0]
    meta = msg["attachments"][0]
    assert meta["name"] == "Чек 203.pdf" and meta["size"] == len(raw)
    with station() as db:
        row = db.get(Attachment, meta["id"])
        assert "Чек" not in row.filename and "receipt" not in row.content
    path = API + "/messages/" + msg["id"]
    url = path + "/files/" + meta["id"]
    assert other.get(url).status_code == 404
    assert owner.get(url, headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403
    response = owner.get(url)
    assert response.content == raw and response.headers["content-disposition"].startswith("attachment; ")
    assert response.headers["content-type"] == "application/octet-stream"
    assert response.headers["cache-control"] == "no-store" and response.headers["x-content-type-options"] == "nosniff"
    assert owner.delete(path).status_code == 200
    assert owner.get(url).status_code == 404
    with station() as db:
        assert db.get(Attachment, meta["id"]) is None


def test_unsafe_attachments_fail_closed(members, station):
    owner, _, card, _ = members
    def unavailable(_):
        raise TimeoutError()
    for name, mime, raw, scan in [
        ("../doc.txt", "text/plain", b"sample", lambda _: ""),
        ("fake.pdf", "application/pdf", b"sample", lambda _: ""),
        ("pic.svg", "image/svg+xml", b"sample", lambda _: ""),
        ("doc.txt", "text/plain", b"sample", unavailable),
        ("doc.txt", "text/plain", b"sample", None),
        ("doc.txt", "text/plain", b"sample", lambda _: "scanner_detected"),
    ]:
        with_attachment(station, card, name, mime, raw, scan)
    with_attachment(station, card, "hello.txt", "text/plain", b"sample", reason="scanner_uncertain")
    rows = owner.get(API + "/messages").json()["items"]
    assert len(rows) == 7 and all(r["state"] == "quarantine" and "attachments" not in r for r in rows)
    with station() as db:
        assert db.scalar(select(Attachment)) is None


def test_sender_approval_required_before_file_access(members, station):
    owner, other, card, path = members
    assert owner.patch(path + "/email-settings", json={"version": 1, "screen_senders": True}).status_code == 200
    raw = b"%PDF-1.6\nreceipt\n%%EOF"
    name = "Чек № 23.12.2026 (1).pdf"
    with_attachment(station, card, name, "application/pdf", raw)
    msg = owner.get(API + "/messages").json()["items"][0]
    assert msg["state"] == "request" and "attachments" not in msg
    with station() as db:
        row = db.scalar(select(Attachment))
        file = API + "/messages/" + msg["id"] + "/files/" + row.id
    assert owner.get(file).status_code == 404
    accepted = owner.post(API + "/messages/" + msg["id"] + "/decision", json={"action": "once"})
    assert accepted.status_code == 200 and accepted.json()["attachments"][0]["name"] == name
    assert owner.get(path + "/senders").json() == {"items": []}
    assert owner.get(file).content == raw
    assert other.get(file).status_code == 404
    assert owner.get(API + "/messages/" + msg["id"]).json()["attachments"][0]["name"] == name


def test_file_name_rules_and_document_containers():
    from io import BytesIO
    from zipfile import ZipFile, ZIP_DEFLATED
    from app.attachments import FILE_LIMIT, office_document, unpack, matches

    def part(name, body=b"ok"):
        email = EmailMessage()
        email.add_attachment(body, maintype="text", subtype="plain", filename=name)
        return unpack(next(email.iter_attachments()))

    assert part("Счёт № 3 [02.09].txt")
    for unsafe in ("con.txt", "aux.txt", ".txt", "/a.txt", "file.exe.txt", "..\\a.txt", "ab\u202Etxt.txt",
                   "a..txt", "test.txt.js", "a" * 140 + ".txt"):
        assert not part(unsafe)
    assert not part("large.txt", b"a" * (FILE_LIMIT + 1))
    assert not part("x.txt", b"\xff")
    assert not part("x.txt", b"\x00")
    assert not part(None)
    assert not part("а" * 123 + ".txt")
    assert not part("a" * 151 + ".txt")

    def container(*names):
        out = BytesIO()
        with ZipFile(out, "w") as archive:
            for n in ("[Content_Types].xml", "word/document.xml", *names):
                archive.writestr(n, "<doc/>")
        return out.getvalue()

    assert matches("docx", container("word/styles.xml"))
    limit = BytesIO()
    with ZipFile(limit, "w", compression=ZIP_DEFLATED) as doc:
        doc.writestr("word/document.xml", b" " * (20 * 1024**2 + 1))
        doc.writestr("[Content_Types].xml", b"<xml/>")
    assert not matches("docx", limit.getvalue())
    assert not office_document(b"bad", "docx")
    assert not office_document(b"PK\x03\x04invalid", "docx")
    assert not office_document(container(*(f"word/{i}.xml" for i in range(260))), "docx")
    assert not office_document(container(), "xlsx")
    for name in ("word/vbaProject.bin", "word/embeddings/object.xml", "../unsafe.xml", "word/activeX/obj.xml"):
        assert not office_document(container(name), "docx")


def test_inbound_limits_and_scanner_verdict_are_all_or_nothing(station, members):
    from app.mail_mime import parse_mime
    from app.attachments import COUNT_LIMIT
    owner, _, card, _ = members

    def multipart(count):
        mail = EmailMessage()
        mail["To"], mail["From"] = card["email_alias"]["address"], "sales@books.test"
        mail.set_content("Test")
        for i in range(count):
            mail.add_attachment(("file" + str(i)).encode(), maintype="text", subtype="plain", filename=f"part{i}.txt")
        return mail
    assert parse_mime(multipart(COUNT_LIMIT + 1).as_bytes()).reason
    msg = multipart(2)
    seen = []

    def scan(payload):
        seen.append(payload)
        return "scanner_detected" if payload == b"file1" else ""
    with station() as db:
        spool = accept_envelope(db, [str(msg["To"])], msg.as_bytes(), str(msg["From"]), scan_file=scan)
        assert materialize(db, spool)
    assert seen == [b"file0", b"file1"]
    assert owner.get(API + "/messages").json()["items"][0]["state"] == "quarantine"
    with station() as db:
        assert db.scalar(select(Attachment)) is None


def test_organizer_mobile_and_web_see_same_version(members):
    owner, stranger, card, url = members
    path = url + "/organizer"
    patch = {"star": True, "category": "Работа", "version": 0}
    assert stranger.post(path, json=patch).status_code == 404
    assert owner.post(path, json=patch).json()["organizer"]["version"] == 1
    assert owner.patch(path, json=patch).status_code == 409
    assert owner.get(url).json()["organizer"]["category"] == "Работа"
    assert owner.post(path, json={"folder": "trash", "version": 1}).json()["email_alias"]["state"] == "disabled"
    assert owner.patch(path, json={"version": 2,"folder": "active"}).json()["email_alias"]["state"] == "disabled"


def test_only_owner_sees_forwarding_result_in_thread(station, members):
    from app.mail_service import new_delivery
    from app.models import Delivery
    owner, other, card, _ = members
    deliver(station, card["email_alias"]["address"])
    msg = owner.get(API + "/messages").json()["items"][0]
    assert "forward_state" not in msg
    with station.begin() as db:
        item = db.get(Message, msg["id"])
        forward = new_delivery(db, item.user_id, item.id, "forward", "owner@local.test")
        ident = forward.id
    path = API + "/messages/" + msg["id"]
    thread = API + "/conversations/" + msg["conversation_id"] + "/messages"
    assert owner.get(path).json()["forward_state"] == "queued"
    with station.begin() as db:
        db.get(Delivery, ident).state = "failed"
    result = owner.get(thread).json()["items"][0]
    assert result["forward_state"] == "failed"
    assert "owner@local.test" not in str(result) and "forward_state" in owner.get(path).json()
    assert other.get(thread).status_code == other.get(path).status_code == 404


def test_block_request_and_later_unblock_never_releases_old_file(station, members):
    owner, other, card, path = members
    owner.patch(path + "/email-settings", json={"version": 1, "screen_senders": True}).raise_for_status()
    for name in ("Чек 1.txt", "Чек 2.txt"):
        with_attachment(station, card, name, "text/plain", b"receipt")
    first, second = [API + "/messages/" + r["id"] for r in owner.get(API + "/messages").json()["items"]]
    result = owner.post(first + "/decision", json={"action": "block"})
    assert result.json()["state"] == "quarantine"
    assert owner.post(second + "/decision", json={"action": "allow"}).status_code == 409
    blocked = owner.get(path + "/blocks").json()["items"][0]
    owner.delete(path + "/blocks/" + blocked["id"]).raise_for_status()
    assert owner.post(first + "/decision", json={"action": "once"}).status_code == 409
    assert "attachments" not in owner.get(first).json()
    assert other.post(second + "/decision", json={"action": "once"}).status_code == 404
    assert owner.post(second + "/decision", json={"action": "allow"}).status_code == 200
    rule = owner.get(path + "/senders").json()["items"][0]
    assert owner.delete(path + "/senders/" + rule["id"]).status_code == 200
    assert owner.delete(path + "/senders/" + rule["id"]).status_code == 404


def test_allowed_image_signatures_and_unnamed_inline_photos():
    from app.attachments import matches, unpack
    images = {
        "jpeg": b"\xff\xd8\xffdata\xff\xd9",
        "gif": b"GIF89a...;",
        "webp": b"RIFF\x08\x00\x00\x00WEBPVP8X",
        "png": b"\x89PNG\r\n\x1a\nIEND\xaeB\x60\x82",
    }
    for ext, raw in images.items():
        assert matches(ext, raw)
        assert not matches(ext, raw[:-1])
        part = EmailMessage()
        part.set_content(raw, maintype="image", subtype=ext)
        name, kind, body = unpack(part)
        assert name.startswith("image.") and body == raw and kind == "image/" + ext


def test_rule_and_calendar_quotas_preserve_pending_requests(members, station):
    from app.models import Block, Identity, SenderRule
    owner, _, card, path = members
    owner.patch(path + "/email-settings", json={"version": 1, "screen_senders": True}).raise_for_status()
    deliver(station, card["email_alias"]["address"])
    message = owner.get(API + "/messages").json()["items"][0]
    with station.begin() as db:
        row = db.get(Identity, card["id"])
        for model in (SenderRule, Block):
            db.add_all(model(identity_id=row.id, sender_digest=str(i), sender="test") for i in range(500))
        db.add_all(Reminder(user_id=row.user_id, details="test") for i in range(200))
    for action in ("allow", "silent", "block"):
        response = owner.post(API + "/messages/" + message["id"] + "/decision", json={"action": action})
        assert response.status_code == 409
    assert owner.get(API + "/messages").json()["items"][0]["state"] == "request"
    response = owner.post(API + "/me/reminders", json={"name": "Limit", "first_date": "2027-01-01",
                          "interval": "week", "amount_minor": 1})
    assert response.status_code == 409


def test_suspension_between_session_check_and_write(station, members):
    from fastapi import HTTPException
    from app.models import Identity, User
    from app.workspace import writable
    _, _, card, _ = members
    with station() as db:
        owner = db.get(User, db.get(Identity, card["id"]).user_id)
        owner.status = "suspended"
        db.flush()
        with pytest.raises(HTTPException) as rejection:
            writable(None, owner, db)
        assert rejection.value.status_code == 403


@pytest.mark.parametrize("phase", ["queued", "deferred"])
def test_worker_rechecks_sender_during_delivery_retry(station, members, phase):
    from app.core import seal
    from app.mail_service import new_delivery
    from app.models import Delivery, Identity, User
    from app.worker import build_payload
    owner, _, card, path = members
    dest, sender = "signed-in@inbox.test", "orders@shop.test"
    deliver(station, card["email_alias"]["address"], sender=sender)
    msg = owner.get(API + "/messages").json()["items"][0]
    with station.begin() as db:
        item = db.get(Message, msg["id"])
        user = db.get(User, item.user_id)
        db.get(Identity, card["id"]).forwarding_enabled = True
        user.forwarding = seal(dest, f"user:{user.id}:forwarding")
        forward = new_delivery(db, user.id, item.id, "forward", dest)
        forward.state = phase
        ident = forward.id
        db.flush()
        assert build_payload(db, forward) is not None
    owner.post(path + "/senders", json={"sender": sender.upper(), "silent": True}).raise_for_status()
    with station() as db:
        assert build_payload(db, db.get(Delivery, ident)) is None


def test_revoked_session_after_account_lock_rejected(station, members):
    from types import SimpleNamespace
    from app.models import Device, Identity, User
    from app.workspace import writable
    from fastapi import HTTPException
    browser, another, card, _ = members
    with station() as db:
        owner = db.get(User, db.get(Identity, card["id"]).user_id)
        device = db.scalar(select(Device).where(Device.user_id == owner.id))
        request = SimpleNamespace(state=SimpleNamespace(session=device), cookies=another.cookies)
        with pytest.raises(HTTPException) as rotated:
            writable(request, owner, db)
        assert rotated.value.status_code == 401
        request.cookies = browser.cookies
        assert writable(request, owner, db).id == owner.id
        db.delete(device)
        db.flush()
        with pytest.raises(HTTPException) as rejection:
            writable(request, owner, db)
        assert rejection.value.status_code == 401
