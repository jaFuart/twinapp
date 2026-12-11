"""Runs inside the API container of an isolated staging deployment."""
import argparse
import http.cookiejar
import json
import re
import secrets
import smtplib
import time
import urllib.request
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
from urllib.parse import quote


def poll(read, timeout=100):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        result = read()
        if result:
            return result
        time.sleep(1)
    raise TimeoutError("Не получен ожидаемый ответ локального стенда.")


def collector(address, subject):
    with urllib.request.urlopen("http://mailpit:8025/api/v1/messages?limit=150", timeout=5) as response:
        messages = json.load(response)["messages"]
    for row in messages:
        if row["Subject"] == subject and any(to["Address"] == address for to in row["To"]):
            with urllib.request.urlopen(f"http://mailpit:8025/api/v1/message/{quote(row['ID'])}", timeout=5) as response:
                return json.load(response)


def main():
    parser = argparse.ArgumentParser(description="Сквозная проверка изолированного SMTP-стенда")
    parser.add_argument("--scanner-down", action="store_true",
                        help="Проверить карантин уже принятого письма при остановленном clamav")
    args = parser.parse_args()
    agent = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    headers = {"Origin": "http://localhost:8080", "Content-Type": "application/json"}
    account = f"stage-{secrets.token_hex(4)}@private.test"
    password = secrets.token_urlsafe(24)

    def api(path, body=None, method=None, extra=None):
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request("http://127.0.0.1:8000/api/v1/" + path, data=data,
                                         headers={**headers, **(extra or {})}, method=method)
        with agent.open(request, timeout=10) as response:
            return json.load(response)

    api("auth/register", {"email": account, "password": password, "adult_consent": True})
    sent = poll(lambda: collector(account, "Подтвердите почту для входа в Укрытие"))
    token = re.search(r"#token=([A-Za-z0-9_-]+)", sent["Text"]).group(1)
    api("auth/verify-email", {"token": token})
    headers["X-CSRF-Token"] = api("auth/login", {"email": account, "password": password})["csrf_token"]
    contact = api("identities", {"label": "Проверка почтового стенда"})
    alias = contact["email_alias"]["address"]
    sender = f"shop-{secrets.token_hex(4)}@bookshop.test"

    def deliver(subject, body, recipient=alias, host="mx-stage", port=25):
        mail = EmailMessage()
        mail["To"], mail["From"], mail["Subject"] = recipient, sender, subject
        mail["Message-ID"], mail["Date"] = make_msgid(domain="bookshop.test"), formatdate(usegmt=True)
        mail.set_content(body)
        deadline = time.monotonic() + 60
        while True:
            try:
                with smtplib.SMTP(host, port, local_hostname="mx.bookshop.test", timeout=80) as smtp:
                    smtp.send_message(mail)
                return
            except (smtplib.SMTPConnectError, smtplib.SMTPSenderRefused) as exc:
                # The MTA can issue a temporary refusal while its milter is starting.
                if exc.smtp_code // 100 != 4 or time.monotonic() >= deadline:
                    raise
                time.sleep(2)

    def find(subject):
        return next((row for row in api("messages")["items"] if row["subject"] == subject), None)

    if args.scanner_down:
        deliver("Сканер недоступен", "Контрольное письмо", host="ingress", port=2525)
        item = poll(lambda: find("Сканер недоступен"))
        assert item["state"] == "quarantine" and not item["safe_reply"]
        print("OK: scanner outage -> quarantine without forwarding or reply")
        return
    deliver("Сведения о заказе", "Ваш заказ подготовлен к получению. Напишите нам, когда вам будет удобно его забрать.")
    received = poll(lambda: find("Сведения о заказе"))
    assert received["state"] == "inbox" and received["safe_reply"], received["state"]
    reply = api(f"conversations/{received['conversation_id']}/replies",
                {"reply_to_message_id": received["id"], "body_text": "Получил, спасибо."},
                extra={"Idempotency-Key": secrets.token_hex(16)})
    outgoing = poll(lambda: collector(sender, "Re: Сведения о заказе"))
    assert outgoing["From"]["Address"] == alias and account not in outgoing["Text"]
    assert api("deliveries/" + reply["delivery_id"])["state"] == "accepted_by_provider"
    # This marker is a plain ASCII test phrase for the repository's offline fixture.
    # The message may be refused by the MTA or quarantined by the second stage.
    marker = "UKRYTIE-STAGE-SCANNER-CHECK"
    try:
        deliver("Проверка локальной сигнатуры", marker)
    except smtplib.SMTPDataError as rejection:
        assert rejection.smtp_code // 100 == 5
    else:
        quarantined = poll(lambda: find("Проверка локальной сигнатуры"))
        assert quarantined["state"] == "quarantine" and not quarantined["safe_reply"]
    path = f"identities/{contact['id']}/email-settings"
    api(path, {"version": contact["version"], "state": "disabled"}, method="PATCH")
    for address in (alias, "unissued@alias.ukrytie.test", "somebody@outside.test"):
        try:
            deliver("Проверка отказа", "Проверка приёма только действующих адресов", address)
        except smtplib.SMTPRecipientsRefused as refusal:
            assert refusal.recipients[address][0] // 100 == 5
        else:
            raise AssertionError("MX принял недопустимый адрес.")
    print("OK: Postfix -> Rspamd/ClamAV -> inbox; TLS reply; quarantine; recipient and relay checks")


if __name__ == "__main__":
    main()
