"""Transport configuration is read from the worker deployment, never from a mail request."""
import os
import re
import smtplib
import ssl
from dataclasses import dataclass
from email import policy
from pathlib import Path

from .core import ALIAS_DOMAIN, PRODUCTION


@dataclass(frozen=True, repr=False)
class Submission:
    host: str
    port: int
    tls: ssl.SSLContext | None = None
    username: str | None = None
    password: str | None = None


def _secret(name):
    value, filename = os.getenv(name), os.getenv(name + "_FILE")
    if bool(value) == bool(filename):
        raise ValueError("SMTP credential configuration")
    if filename:
        path = Path(filename)
        if not path.is_file() or path.stat().st_size > 8192:
            raise ValueError("SMTP credential file")
        with path.open("rb") as file:
            value = file.read(8193).decode("ascii").rstrip("\r\n")
    if not value or len(value) > 8192 or not value.isascii() or not value.isprintable():
        raise ValueError("SMTP credential format")
    return value


def _settings():
    mode = os.getenv("UKRYTIE_SMTP_MODE", "local")
    if mode == "provider":
        if (not PRODUCTION or os.getenv("UKRYTIE_SMTP_PROVIDER_APPROVED") != "1"
                or ALIAS_DOMAIN.endswith((".test", ".invalid", ".localhost", ".example"))):
            raise ValueError("SMTP deployment approval")
        host = os.getenv("UKRYTIE_SMTP_HOST", "").lower()
        port = int(os.getenv("UKRYTIE_SMTP_PORT", "0"))
        allowed = os.getenv("UKRYTIE_SMTP_ALLOWED_ENDPOINT", "").lower()
        labels = host.split(".")
        if (not host or len(host) > 253 or not 1 <= port <= 65535 or allowed != f"{host}:{port}"
                or not all(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label) for label in labels)):
            raise ValueError("SMTP deployment endpoint")
        username, password = _secret("UKRYTIE_SMTP_USERNAME"), _secret("UKRYTIE_SMTP_PASSWORD")
    else:
        host = os.getenv("UKRYTIE_SMTP_HOST", "127.0.0.1")
        port = int(os.getenv("UKRYTIE_SMTP_PORT", "1025"))
        if (PRODUCTION or mode not in {"local", "stage-tls"} or not 1 <= port <= 65535
                or host not in {"localhost", "127.0.0.1", "::1", "mailpit"}):
            raise ValueError("Local SMTP configuration")
        username = password = None
    context = None
    if mode != "local":
        ca_path = os.getenv("UKRYTIE_SMTP_CA")
        if mode == "stage-tls" and not ca_path:
            raise ValueError("Local CA required")
        context = ssl.create_default_context(cafile=ca_path or None)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
    return Submission(host, port, context, username, password)


def smtp_submit(payload):
    try:
        config = _settings()
    except (OSError, ValueError):
        return "failed", False
    sender, recipient, message = payload
    if config.username is not None:
        # A development queue may contain aliases from a previous deployment.
        origin = message["From"]
        allowed = {ALIAS_DOMAIN, f"notify.{ALIAS_DOMAIN}"}
        if (not origin or len(origin.addresses) != 1 or origin.addresses[0].domain not in allowed
                or sender.rpartition("@")[2] != f"bounce.{ALIAS_DOMAIN}"):
            return "failed", False
    smtp = None
    stage = "connect"
    try:
        smtp = smtplib.SMTP(config.host, config.port, timeout=10, local_hostname=f"submit.{ALIAS_DOMAIN}")
        smtp.ehlo_or_helo_if_needed()
        if config.tls:
            stage = "tls"
            smtp.starttls(context=config.tls)
            code, _ = smtp.ehlo()
            if code != 250:
                return "deferred", False
        if config.username is not None:
            stage = "auth"
            smtp.login(config.username, config.password)
        stage = "mail"
        code, _ = smtp.mail(sender)
        if code // 100 == 2:
            stage = "rcpt"
            code, _ = smtp.rcpt(recipient)
        if code // 100 == 2:
            stage = "data"
            code, _ = smtp.data(message.as_bytes(policy=policy.SMTP))
        if code // 100 == 2:
            return "accepted_by_provider", False
        return ("deferred" if code // 100 == 4 else "bounced"), stage == "rcpt" and code in {550, 551, 553}
    except smtplib.SMTPResponseException as exc:
        if exc.smtp_code // 100 == 4:
            return "deferred", False
        return ("failed" if stage in {"connect", "tls", "auth"} else "bounced"), False
    except (smtplib.SMTPException, OSError):
        return ("unknown_after_submit" if stage == "data" else "deferred"), False
    finally:
        if smtp is not None:
            smtp.close()
