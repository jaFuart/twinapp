"""Prepare a fresh deployment directory and local secrets. No DNS or provider calls."""
import argparse
import base64
import os
import re
import secrets
from pathlib import Path


def hostname(value):
    name = value.rstrip(".").encode("idna").decode("ascii").lower()
    labels = name.split(".")
    if (len(name) > 253 or len(labels) < 2 or labels[-1].isdigit()
            or labels[-1] in {"localhost", "test", "example", "invalid"}
            or any(not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label) for label in labels)):
        raise argparse.ArgumentTypeError("Укажите полностью квалифицированное доменное имя.")
    return name


def create(folder, web, alias, mx, smtp, port):
    folder = folder.resolve()
    if any(c in str(folder) for c in "'\r\n"):
        raise ValueError("Выберите каталог без кавычек и переводов строки.")
    folder.mkdir(mode=0o700, parents=True, exist_ok=False)
    for name in ("secrets", "web-tls", "mx-tls"):
        (folder / name).mkdir(mode=0o700)
    definitions = folder / "clamdb"
    definitions.mkdir()
    definitions.chmod(0o755)
    for name in ("db_admin", "db_application", "db_lookup", "master_key", "smtp_username", "smtp_password"):
        value = (base64.urlsafe_b64encode(secrets.token_bytes(32)).decode() if name == "master_key"
                 else secrets.token_hex(32))
        path = folder / "secrets" / name
        with os.fdopen(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w", newline="\n") as file:
            if not name.startswith("smtp_"):
                file.write(value + "\n")
    endpoint = f"{smtp}:{port}" if smtp else ""
    (folder / "public.env").write_text(
        f"UKRYTIE_DEPLOY_DIR='{folder.as_posix()}'\nUKRYTIE_WEB_HOST={web}\nUKRYTIE_ALIAS_DOMAIN={alias}\n"
        f"UKRYTIE_MX_HOST={mx}\nUKRYTIE_SMTP_HOST={smtp}\nUKRYTIE_SMTP_PORT={port}\n"
        f"UKRYTIE_SMTP_ALLOWED_ENDPOINT={endpoint}\nUKRYTIE_SMTP_PROVIDER_APPROVED=0\n"
        + ("" if smtp else "UKRYTIE_PAUSE_OUTBOUND=1\nUKRYTIE_PILOT_INVITES=1\n"),
        encoding="utf-8")
    (folder / "dns-records.txt").write_text(
        f"; Replace PUBLIC_IPV4 before applying these records in the authoritative zone.\n"
        f"{web}. 300 IN A PUBLIC_IPV4\n{mx}. 300 IN A PUBLIC_IPV4\n"
        f"{alias}. 300 IN MX 10 {mx}.\nnotify.{alias}. 300 IN MX 10 {mx}.\n"
        "; Obtain DKIM, SPF and custom return-path records from the submission provider.\n",
        encoding="utf-8")
    print("Созданы public.env и отдельные ключи. Добавьте TLS и базы антивируса.")
    if not smtp:
        print("Закрытый режим по приглашениям. Исходящая почта отключена.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Начальная настройка публичного почтового стенда Твина")
    parser.add_argument("--directory", type=Path, required=True, help="Новый каталог вне исходников")
    for option in ("web-host", "alias-domain", "mx-host"):
        parser.add_argument("--" + option, type=hostname, required=True)
    outbound = parser.add_mutually_exclusive_group(required=True)
    outbound.add_argument("--smtp-host", type=hostname)
    outbound.add_argument("--receive-only", action="store_true", help="Закрытый режим без исходящей почты")
    parser.add_argument("--smtp-port", type=int, default=587)
    args = parser.parse_args()
    if not 1 <= args.smtp_port <= 65535:
        parser.error("Некорректный SMTP-порт")
    create(args.directory, args.web_host, args.alias_domain, args.mx_host, args.smtp_host or "", args.smtp_port)

