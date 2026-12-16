import json
import re
import secrets
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser
from html.parser import HTMLParser

import pytest

from app.core import PUBLIC_URL
from app.mail_templates import NOTICES, apply_service_body, notice_payload


class NoticeMarkup(HTMLParser):
    def __init__(self):
        super().__init__()
        self.images = []
        self.links = []

    def handle_starttag(self, tag, attrs):
        assert tag not in {"script", "iframe", "form", "object", "link", "input"}
        values = dict(attrs)
        if tag == "a":
            self.links.append(values["href"])
        if tag == "img":
            self.images.append(values["src"])


@pytest.mark.parametrize("key,action", [
    ("verify", "verify-email"), ("reset", "reset"), ("forwarding", "forwarding"),
    ("email_change", "email-change"), ("email_changed", ""), ("password_changed", ""),
    ("forwarding_changed", ""), ("test", ""), ("help", ""),
])
def test_notice_rendering_over_smtp(key, action):
    token = secrets.token_urlsafe(32) if action else ""
    expected = PUBLIC_URL + "/" + (f"?action={action}#token={token}" if action else "")
    notice = NOTICES[key]
    subject, payload = notice_payload(key, token)
    outgoing = EmailMessage(policy=policy.SMTP)
    outgoing["Subject"] = subject
    assert apply_service_body(outgoing, subject, payload)
    wire = outgoing.as_bytes()
    assert max(map(len, wire.splitlines())) <= 998
    msg = BytesParser(policy=policy.SMTP).parsebytes(wire)
    assert not any(part.defects for part in msg.walk())
    assert str(msg["Subject"]) == notice.subject
    assert [part.get_content_type() for part in msg.walk()] == [
        "multipart/alternative", "text/plain", "multipart/related", "text/html", "image/png",
    ]
    plain = msg.get_body(("plain",)).get_content()
    html = msg.get_body(("html",)).get_content()
    assert len(html.encode()) < 16 * 1024
    assert "url(" not in html.lower()
    assert not re.search(r"\$[a-z]+", html)
    assert all(item in plain and item in html for item in (notice.heading, notice.intro, notice.note, notice.button))
    assert ("30 минут" in plain) == ("30 минут" in html) == bool(action)
    assert expected in plain.splitlines()
    assert plain.count("#token=") == html.count("#token=") == int(bool(action))
    markup = NoticeMarkup()
    markup.feed(html)
    assert markup.links == [expected]
    image = next(p for p in msg.walk() if p.get_content_type() == "image/png")
    assert image.get_content_disposition() == "inline"
    assert image.get_content().startswith(b"\x89PNG")
    assert markup.images == ["cid:" + image["Content-ID"][1:-1]]


@pytest.mark.parametrize("url", [
    "https://other.invalid/", "javascript:alert(1)", PUBLIC_URL + "/?action=verify-email#token=short",
    PUBLIC_URL + "/?action=reset#token=" + "a" * 43, PUBLIC_URL + '/" onclick="alert(1)',
    PUBLIC_URL + "/?action=verify-email#token=" + "a" * 43 + "&next=elsewhere", None,
])
def test_unexpected_link_never_becomes_a_button(url):
    subject, payload = notice_payload("verify", secrets.token_urlsafe(32))
    unsafe = json.dumps({**json.loads(payload), "url": url})
    msg = EmailMessage()
    assert not apply_service_body(msg, subject, unsafe)
    assert msg.get_payload() is None


def test_unknown_or_corrupted_notices_are_not_sent():
    title, data = notice_payload("password_changed")
    for payload in ("{", "{}", '{"v":1,"template":"missing"}', data.replace('"v": 1', '"v": 2')):
        assert not apply_service_body(EmailMessage(), title, payload)
    assert not apply_service_body(EmailMessage(), "Wrong subject", data)
    with pytest.raises(ValueError):
        notice_payload("verify")
    with pytest.raises(ValueError):
        notice_payload("test", secrets.token_urlsafe(32))


def test_pre_upgrade_notice_remains_plain_text():
    msg = EmailMessage()
    old = "Откройте ссылку и подтвердите действие в кабинете.\n\n" + PUBLIC_URL + "/?action=reset#token=fixture"
    assert apply_service_body(msg, "Восстановление пароля в Твине", old)
    assert msg.get_content_type() == "text/plain"
    assert msg.get_content().strip() == old
