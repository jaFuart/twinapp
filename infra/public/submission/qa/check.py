"""Run in the offline test image with --network=none and no production credentials."""
import base64
import email.policy
from email.parser import BytesParser
import os
import queue
import secrets
import smtplib
import socket
import ssl
import subprocess
import time
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
from pathlib import Path

import dkim
from aiosmtpd.controller import Controller


DOMAIN = os.getenv("UKRYTIE_ALIAS_DOMAIN", "mask.example.org")
MX = os.getenv("UKRYTIE_MX_HOST", "mx." + DOMAIN)
TO = "customer@recipient.example.org"
SENDER = f"b-{secrets.token_hex(16)}@bounce.{DOMAIN}"
TLS = Path("/mx-tls")
KEYS = Path("/run/secrets")
INBOX = queue.Queue()
REPORTS = queue.Queue()
FAILED = "unavailable@recipient.example.org"


def openssl(*command):
    return subprocess.check_output(["openssl", *command], stderr=subprocess.PIPE)


def provision():
    assert set(name for _, name in socket.if_nameindex()) == {"lo"}, "Use --network none"
    os.environ.update(UKRYTIE_ALIAS_DOMAIN=DOMAIN, UKRYTIE_MX_HOST=MX)
    if not (KEYS / "submission_dkim").exists():
        KEYS.mkdir(exist_ok=True, parents=True)
        TLS.mkdir(exist_ok=True)
        (KEYS / "smtp_username").write_text("worker-" + secrets.token_hex(12))
        (KEYS / "smtp_password").write_text(secrets.token_hex(32))
        openssl("genrsa", "-traditional", "-out", KEYS / "submission_dkim", "2048")
        openssl("req", "-newkey", "rsa:2048", "-nodes", "-x509", "-days", "1",
                "-subj", "/CN=" + MX, "-addext", "subjectAltName=DNS:" + MX,
                "-out", TLS / "fullchain.pem", "-keyout", TLS / "privkey.pem")
        Path("/usr/local/share/ca-certificates/test-mx.crt").write_bytes((TLS / "fullchain.pem").read_bytes())
        subprocess.run(["update-ca-certificates"], check=True, stdout=subprocess.DEVNULL)
    with open("/etc/hosts", "a", encoding="ascii") as hosts:
        hosts.write(f"\n127.0.0.1 {MX} ingress\n")
    # Replace public routing only. Exercise the real ACL, authentication, TLS and signer.
    path = Path("/opt/exim.conf.template")
    txt = path.read_text().replace("route_list = * ingress byname", "route_list = * ingress byname\n  self = send")
    start, end = txt.index("\ndirect:\n"), txt.index("\nbegin transports")
    route = (
        "\ntest_receiver:\n  driver = manualroute\n  domains = recipient.example.org\n"
        f"  route_list = * {MX} byname\n  self = send\n  transport = signed_smtp\n\n"
    )
    path.write_text((txt[:start] + route + txt[end:]).replace("  dkim_domain =", "  port = 2526\n  dkim_domain ="))


class Receiver:
    async def handle_DATA(self, server, session, envelope):
        assert session.ssl and envelope.mail_from == SENDER
        if envelope.rcpt_tos == [FAILED]:
            return "550 5.1.1 Unknown test recipient"
        assert envelope.rcpt_tos == [TO]
        INBOX.put(envelope.original_content)
        return "250 2.0.0 Accepted"


class Reports:
    async def handle_DATA(self, server, session, envelope):
        assert envelope.mail_from in ("", "<>") and envelope.rcpt_tos == [SENDER]
        REPORTS.put(envelope.original_content)
        return "250 2.0.0 Recorded"


def wait_port():
    for _ in range(60):
        try:
            with socket.create_connection(("127.0.0.1", 587), timeout=0.4):
                return
        except OSError:
            time.sleep(0.15)
    raise RuntimeError("Submission did not start")


def sample(sender):
    message = EmailMessage(policy=email.policy.SMTP)
    message["From"] = sender
    message["To"] = TO
    message["Message-ID"] = make_msgid(domain=DOMAIN)
    message["Subject"] = "\u041a\u043e\u0434 \u043f\u043e\u0434\u0442\u0432\u0435\u0440\u0436\u0434\u0435\u043d\u0438\u044f"
    message["Date"] = formatdate(usegmt=True)
    message.set_content("Test message for the private delivery check.")
    return message


def expect_rejection(response, name):
    assert 500 <= response[0] < 600, (name, response[0])


def validate():
    key = openssl("pkey", "-in", KEYS / "submission_dkim", "-pubout", "-outform", "DER")
    def lookup(name, timeout=5):
        assert name.rstrip(b".") == b"twin1._domainkey." + DOMAIN.encode()
        return b"v=DKIM1; k=rsa; p=" + base64.b64encode(key)

    user = (KEYS / "smtp_username").read_text().strip()
    password = (KEYS / "smtp_password").read_text().strip()
    with smtplib.SMTP(MX, 587, local_hostname="submit." + DOMAIN, timeout=9) as server:
        server.ehlo()
        assert server.has_extn("starttls") and not server.has_extn("auth")
        expect_rejection(server.mail(SENDER), "clear text")
        server.starttls(context=ssl.create_default_context())
        server.ehlo()
        assert server.has_extn("auth")
        expect_rejection(server.mail(SENDER), "unauthenticated")
        try:
            server.login(user, "deliberately-invalid")
        except smtplib.SMTPAuthenticationError as err:
            assert err.smtp_code == 535
        else:
            raise AssertionError("Invalid password accepted")
        server.login(user, password)
        expect_rejection(server.mail("forged@unrelated.example"), "return path")
        server.rset()
        assert server.mail(SENDER)[0] == 250
        expect_rejection(server.rcpt("loop@" + DOMAIN), "self-address")
        server.rset()
        assert server.mail(SENDER)[0] == 250
        assert server.rcpt(TO)[0] == 250
        assert server.rcpt("another@recipient.example.org")[0] in (452, 550, 552)
        server.rset()
        print("TLS, AUTH, sender, loop and recipient limits passed", flush=True)
        first = sample(f"service@notify.{DOMAIN}")
        invalid = [sample("intruder@external.example"), sample("one@" + DOMAIN + ", two@" + DOMAIN)]
        copied = sample(f"service@notify.{DOMAIN}")
        copied["Cc"] = "additional@recipient.example.org"
        invalid.append(copied)
        for msg in invalid:
            try:
                server.send_message(msg, from_addr=SENDER, to_addrs=[TO])
            except smtplib.SMTPDataError as err:
                assert 500 <= err.smtp_code < 600, err.smtp_code
            else:
                raise AssertionError("Invalid header accepted")
        for sender in (first, sample(f"forward@notify.{DOMAIN}"), sample(f"private@{DOMAIN}")):
            assert not server.send_message(sender, from_addr=SENDER, to_addrs=[TO])
            received = INBOX.get(timeout=12)
            assert dkim.verify(received, dnsfunc=lookup)
            assert not dkim.verify(received + b"changed\r\n", dnsfunc=lookup)
            assert b"DKIM-Signature:" in received and b"127.0.0.1" not in received
            assert b"submit." + DOMAIN.encode() not in received
        assert INBOX.empty()
        missing = sample(f"service@notify.{DOMAIN}")
        missing.replace_header("To", FAILED)
        server.send_message(missing, from_addr=SENDER, to_addrs=[FAILED])
        raw = REPORTS.get(timeout=12)
        assert b"Test message for the private delivery check" not in raw
        report = BytesParser(policy=email.policy.default).parsebytes(raw)
        assert report.get_content_type() == "multipart/report" and not report.defects
        status = list(report.iter_parts())[1].get_payload()
        assert len(status) == 2 and status[0].get("Reporting-MTA")
        assert status[1]["Action"] == "failed" and status[1]["Status"].startswith("5.")
        assert status[1]["Final-Recipient"].split(";")[1].strip() == FAILED
        print("Permanent rejection produced a correlated DSN without the original message", flush=True)
        print("DKIM verified on service, forward and reply; tamper tests passed", flush=True)


def main():
    provision()
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.load_cert_chain(TLS / "fullchain.pem", TLS / "privkey.pem")
    receiver = Controller(Receiver(), hostname="127.0.0.1", port=2526, tls_context=tls, require_starttls=True)
    reports = Controller(Reports(), hostname="127.0.0.1", port=2525)
    receiver.start()
    reports.start()
    daemon = subprocess.Popen(["sh", "/opt/start.sh"])
    try:
        wait_port()
        validate()
        subprocess.run(["sh", "/opt/start.sh", "reload"], check=True)
        time.sleep(0.4)
        wait_port()
        assert daemon.poll() is None
        print("Certificate reload passed", flush=True)
    finally:
        if daemon.poll() is None:
            daemon.terminate()
            daemon.wait(timeout=10)
        receiver.stop()
        reports.stop()


if __name__ == "__main__":
    main()
