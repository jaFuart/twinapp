"""Inject file secrets and drop root before running an application component."""
import os
import pwd
import sys
from pathlib import Path
from urllib.parse import quote


def secret(name):
    value = (Path("/run/secrets") / name).read_text(encoding="ascii").rstrip("\r\n")
    if not value or not value.isprintable():
        raise SystemExit(f"Отсутствует секрет развёртывания {name}.")
    return value


def main():
    owner = pwd.getpwnam("ukrytie")
    os.environ["UKRYTIE_MASTER_KEY"] = secret("master_key")
    os.environ["UKRYTIE_DATABASE_URL"] = "postgresql+psycopg://ukrytie:" + quote(secret("db_application"), safe="") + "@db:5432/ukrytie"
    if sys.argv[1:] == ["python", "-m", "app.worker"]:
        if os.environ.get("UKRYTIE_SMTP_PROVIDER_APPROVED") != "1":
            os.environ["UKRYTIE_PAUSE_OUTBOUND"] = "1"
        else:
            os.environ["UKRYTIE_SMTP_USERNAME"] = secret("smtp_username")
            os.environ["UKRYTIE_SMTP_PASSWORD"] = secret("smtp_password")
    ledger = Path(os.environ["UKRYTIE_DELETION_LEDGER"])
    ledger.mkdir(exist_ok=True, mode=0o700)
    os.chown(ledger, owner.pw_uid, owner.pw_gid)
    os.chmod(ledger, 0o700)
    if sys.argv[1] == "uvicorn":
        os.chown("/run/ukrytie-http", owner.pw_uid, owner.pw_gid)
        os.chmod("/run/ukrytie-http", 0o755)
    os.setgroups([])
    os.setgid(owner.pw_gid)
    os.setuid(owner.pw_uid)
    os.execvp(sys.argv[1], sys.argv[1:])


if __name__ == "__main__":
    main()

