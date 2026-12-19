"""Private spool receiver. In the public deployment only Postfix accepts Internet SMTP."""
import asyncio
import logging
import os
import signal
import ssl
import threading

from aiosmtpd.controller import Controller
from sqlalchemy.exc import SQLAlchemyError

from .core import ALIAS_DOMAIN, PRODUCTION
from .db import SessionLocal
from .mail_mime import MAX_MIME
from .mail_returns import check_return, is_return, record_return
from .mail_service import HELP_ADDRESS, SMTPRefusal, accept_envelope, rcpt_identity


class Handler:
    def __init__(self, sessions=SessionLocal):
        self.sessions = sessions

    def check_recipient(self, address, sender=None):
        if address.lower() == HELP_ADDRESS:
            return
        with self.sessions() as db:
            if is_return(address):
                return check_return(db, address, sender)
            rcpt_identity(db, address)

    def store(self, addresses, raw, sender, peer, helo):
        stage = os.getenv("UKRYTIE_SCAN_PROFILE", "local")
        if stage not in {"local", "staging", "public"} or (PRODUCTION and stage != "public"):
            raise SMTPRefusal("451 4.3.0 Scanner configuration unavailable")
        reason = ""
        if stage in {"staging", "public"}:
            from .mail_scan import content_verdict
            reason = content_verdict(raw)
        with self.sessions() as db:
            if any(is_return(address) for address in addresses):
                if len(addresses) == 1 and not reason:
                    record_return(db, addresses[0], sender, raw)
                return
            from .mail_scan import clam_verdict
            return accept_envelope(db, addresses, raw, sender, peer, helo, scan_reason=reason,
                                   scan_file=clam_verdict if stage in {"staging", "public"} else None)

    async def handle_RCPT(self, server, session, envelope, address, rcpt_options):
        if len(envelope.rcpt_tos) >= 20:
            return "452 4.5.3 Recipient limit exceeded"
        if envelope.rcpt_tos and (is_return(address) or is_return(envelope.rcpt_tos[0])):
            return "452 4.5.3 Separate transaction required"
        try:
            await asyncio.to_thread(self.check_recipient, address, envelope.mail_from)
        except SMTPRefusal as exc:
            return exc.response
        except SQLAlchemyError:
            return "451 4.3.0 Recipient lookup unavailable"
        if address.lower() not in envelope.rcpt_tos:
            envelope.rcpt_tos.append(address.lower())
        return "250 2.1.5 OK"

    async def handle_DATA(self, server, session, envelope):
        try:
            await asyncio.to_thread(self.store, envelope.rcpt_tos, envelope.original_content,
                                    envelope.mail_from, session.peer, session.host_name)
        except SMTPRefusal as exc:
            return exc.response
        except (SQLAlchemyError, OSError):
            return "451 4.3.0 Temporary storage failure"
        return "250 2.0.0 Queued"


def build_controller(handler, hostname, port, tls_context=None):
    return Controller(handler, hostname=hostname, port=port, server_hostname=f"mx.{ALIAS_DOMAIN}",
                      data_size_limit=MAX_MIME, enable_SMTPUTF8=False, decode_data=False,
                      auth_exclude_mechanism=["PLAIN", "LOGIN"], tls_context=tls_context,
                      timeout=60, command_call_limit={"RCPT": 80, "*": 50})


def main():
    if PRODUCTION:
        if os.getenv("UKRYTIE_SCAN_PROFILE") != "public" or ALIAS_DOMAIN.endswith((".test", ".invalid", ".example", ".localhost")):
            raise SystemExit("Для внутреннего приёмника нужен настроенный публичный почтовый профиль.")
    elif not ALIAS_DOMAIN.endswith(".test") or os.getenv("UKRYTIE_SCAN_PROFILE") == "public":
        raise SystemExit("Локальный SMTP принимает только тестовую зону .test.")
    # aiosmtpd can log envelopes and complete command lines. Keep them out of deployment logs.
    logging.getLogger("mail.log").disabled = True
    context = None
    cert, key = os.getenv("UKRYTIE_INGRESS_TLS_CERT"), os.getenv("UKRYTIE_INGRESS_TLS_KEY")
    if cert or key:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.load_cert_chain(cert, key)
    controller = build_controller(Handler(), os.getenv("UKRYTIE_INGRESS_BIND", "127.0.0.1"),
                                  int(os.getenv("UKRYTIE_INGRESS_PORT", "2525")), context)
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    controller.start()
    try:
        stop.wait()
    except KeyboardInterrupt:
        pass
    finally:
        controller.stop()


if __name__ == "__main__":
    main()
