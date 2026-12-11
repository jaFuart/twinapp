"""Encrypted snapshots and offline restore drills for the local Ukrytie development stack."""

import argparse
import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import shutil
import sqlite3
import struct
import subprocess
import sys
import tempfile
import time
import uuid
from contextlib import closing
from pathlib import Path

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

ROOT = Path(__file__).resolve().parents[1]
MAGIC = b"UKRYTIE-BACKUP-1\x00"
CHUNK = 1024 * 1024
MINUTE = 60


def canonical(data):
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()


def keyfile(path):
    data = path.read_bytes()
    if len(data) != 32:
        raise ValueError(f"Файл {path.name} должен содержать 32 байта ключа")
    return data


def signed(key, domain, body):
    return hmac.digest(key, domain + canonical(body), "sha256").hex()


def exclusive(path, data):
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(fd, "wb") as file:
        file.write(data)
        file.flush()
        os.fsync(file.fileno())


def entries(folder, master, copy_to=None):
    if not folder.is_dir():
        raise ValueError("Требуется независимый каталог актуального журнала удаления")
    lookup = hmac.digest(master, b"ukrytie/lookup/v1", "sha256")
    index = {}
    for path in sorted(folder.glob("*.json")):
        raw = path.read_bytes()
        record = json.loads(raw)
        mac = record.pop("mac", "")
        if (record.get("schema") != 1 or record.get("id") != path.stem
                or record.get("state") not in {"pending", "cancelled", "purged"}
                or not hmac.compare_digest(mac, signed(lookup, b"deletion-ledger-v1:", record))):
            raise ValueError("Запись журнала не прошла проверку подлинности")
        index[path.stem] = {"at": record["at"], "state": record["state"], "sha256": hashlib.sha256(raw).hexdigest()}
        if copy_to:
            exclusive(copy_to / path.name, raw)
    return index


def checkpoint(args):
    master = keyfile(args.master_key)
    record = {"schema": 1, "created_at": int(time.time()), "entries": entries(args.ledger, master)}
    record["mac"] = signed(master, b"ukrytie/ledger-checkpoint/v1:", record)
    exclusive(args.out, canonical(record))


def verified_index(args, master, manifest, copy_to):
    current = json.loads(args.checkpoint.read_bytes())
    mac = current.pop("mac", "")
    if not hmac.compare_digest(mac, signed(master, b"ukrytie/ledger-checkpoint/v1:", current)):
        raise ValueError("Подпись контрольного списка журнала некорректна")
    stamp = current["created_at"]
    if (current.get("schema") != 1 or stamp < manifest["started_at"]
            or not 0 <= time.time() - stamp <= 15 * MINUTE):
        raise ValueError("Нужен свежий контрольный список журнала, созданный после резервной копии")
    actual = entries(args.ledger, master, copy_to)
    if actual != current["entries"]:
        raise ValueError("Набор записей отличается от актуального подписанного списка")
    for ident, old in manifest["ledger"].items():
        new = actual.get(ident)
        if not new or new["at"] < old["at"] or (old["state"] == "purged" and new != old):
            raise ValueError("В журнале отсутствует решение, известное на момент снимка")
    return actual


def portable_transfer(source, dest, cipher, limit=None):
    while limit is None or limit > 0:
        block = source.read(CHUNK if limit is None else min(CHUNK, limit))
        if not block:
            if limit:
                raise ValueError("Неполная резервная копия")
            return
        dest.write(cipher.update(block))
        if limit is not None:
            limit -= len(block)


def compose(project):
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", project):
        raise ValueError("Недопустимое имя проекта Compose")
    return ["docker", "compose", "-f", str(ROOT / "compose.yaml"), "-p", project]


def snapshot(args):
    backup_key, master = keyfile(args.backup_key), keyfile(args.master_key)
    if hmac.compare_digest(backup_key, master):
        raise ValueError("Используйте независимый ключ резервных копий")
    if args.out.exists():
        raise FileExistsError(args.out)
    manifest = {"schema": 1, "engine": "sqlite" if args.sqlite else "postgres",
                "started_at": int(time.time()), "ledger": entries(args.ledger, master),
                "salt": secrets.token_hex(16)}
    manifest["master_mac"] = signed(master, b"ukrytie/backup-master/v1:", manifest)
    meta = canonical(manifest)
    with tempfile.TemporaryDirectory(dir=args.out.parent) as temp:
        scratch = Path(temp)
        dump = scratch / "source.dump"
        if args.sqlite:
            uri = args.sqlite.resolve(strict=True).as_uri() + "?mode=ro"
            with closing(sqlite3.connect(uri, uri=True)) as source, closing(sqlite3.connect(dump)) as dest:
                source.backup(dest)
        else:
            with dump.open("xb") as file:
                subprocess.run([*compose(args.compose_project), "exec", "-T", "db", "pg_dump",
                    "-U", "ukrytie", "-d", "ukrytie", "-Fc", "--no-owner", "--no-acl"], stdout=file, check=True)
        nonce = secrets.token_bytes(12)
        cipher = Cipher(algorithms.AES(backup_key), modes.GCM(nonce)).encryptor()
        cipher.authenticate_additional_data(MAGIC)
        sealed = scratch / "snapshot"
        with sealed.open("xb") as output, dump.open("rb") as source:
            output.write(MAGIC + nonce)
            output.write(cipher.update(struct.pack(">I", len(meta)) + meta))
            portable_transfer(source, output, cipher)
            output.write(cipher.finalize() + cipher.tag)
            output.flush()
            os.fsync(output.fileno())
        os.chmod(sealed, 0o600)
        if os.name == "nt":
            os.rename(sealed, args.out)
        else:
            os.link(sealed, args.out)


def decrypt(args, directory):
    raw = directory / "verified.payload"
    with args.snapshot.open("rb") as source, raw.open("xb") as dest:
        size = os.fstat(source.fileno()).st_size
        if source.read(len(MAGIC)) != MAGIC or size <= len(MAGIC) + 32:
            raise ValueError("Неизвестный формат снимка")
        nonce = source.read(12)
        source.seek(-16, os.SEEK_END)
        tag = source.read(16)
        source.seek(len(MAGIC) + 12)
        cipher = Cipher(algorithms.AES(keyfile(args.backup_key)), modes.GCM(nonce, tag)).decryptor()
        cipher.authenticate_additional_data(MAGIC)
        portable_transfer(source, dest, cipher, size - len(MAGIC) - 12 - 16)
        dest.write(cipher.finalize())
    dump = directory / "verified.dump"
    with raw.open("rb") as source, dump.open("xb") as dest:
        length, = struct.unpack(">I", source.read(4))
        if length > 16 * CHUNK:
            raise ValueError("Превышен размер заголовка резервной копии")
        meta = json.loads(source.read(length))
        mac = meta.pop("master_mac", "")
        if meta["schema"] != 1 or not hmac.compare_digest(mac, signed(keyfile(args.master_key),
                b"ukrytie/backup-master/v1:", meta)):
            raise ValueError("Мастер-ключ не соответствует снимку")
        shutil.copyfileobj(source, dest, CHUNK)
    return meta, dump


def replay():
    # This subprocess runs only inside a dedicated SQLite directory or the isolated PG namespace.
    pg = os.environ.get("UKRYTIE_DRILL_PG") == "1"
    local = Path(os.environ["UKRYTIE_DATA_DIR"])
    url = os.environ["UKRYTIE_DATABASE_URL"]
    if os.getenv("UKRYTIE_PAUSE_OUTBOUND") != "1" or os.getenv("UKRYTIE_PAUSE_INBOUND") != "1":
        raise ValueError("Требуется изолированное окружение drill")
    if pg:
        if not Path("/.dockerenv").exists() or url != "postgresql+psycopg://postgres@127.0.0.1:5432/drill":
            raise ValueError("Требуется временный контейнер PostgreSQL")
        restored_ledger = Path(os.environ["UKRYTIE_DELETION_LEDGER"])
        restored_ledger.mkdir(mode=0o700, exist_ok=False)
        for record in json.load(sys.stdin):
            ident = str(uuid.UUID(record["id"]))
            exclusive(restored_ledger / (ident + ".json"), canonical(record))
    elif (url != "sqlite:///" + (local / "verified.dump").resolve().as_posix()
          or not (local / "drill.marker").exists()):
        raise ValueError("Ожидалась временная SQLite-копия процесса drill")
    def deny_network(event, args):
        if event == "socket.connect" and (not pg or args[1] != ("127.0.0.1", 5432)):
            raise PermissionError("Исходящие подключения во время восстановления запрещены")
        if event in {"socket.bind", "socket.sendto"}:
            raise PermissionError("Сетевые сервисы во время восстановления запрещены")
    sys.addaudithook(deny_network)
    sys.path.insert(0, os.getcwd())
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import delete, func, select, text
    from app.core import open_seal
    from app.dataops import replay_deletions, sweep
    from app.db import SessionLocal
    from app.models import Delivery, ExtensionAccess, ExtensionPairing, Message, User
    from app.sharing import ContactShare

    # Migrate only this isolated copy, then discard credentials that may have been
    # revoked since the snapshot. Site/identity associations are kept.
    command.upgrade(Config("alembic.ini"), "head")
    with SessionLocal.begin() as db:
        db.execute(delete(ExtensionAccess))
        db.execute(delete(ExtensionPairing))
        db.execute(delete(ContactShare))
    count = replay_deletions()
    sweep()
    with SessionLocal() as db:
        revision = db.scalar(text("select version_num from alembic_version"))
        user = db.scalar(select(User).limit(1))
        if user:
            open_seal(user.email, f"user:{user.id}:email")
        item = db.scalar(select(Message).limit(1))
        if item:
            open_seal(item.body_text, f"message:{item.id}:body_text")
        pending = db.scalar(select(func.count()).select_from(Delivery).where(
            Delivery.state.in_(["queued", "deferred", "submitting", "unknown_after_submit"])))
        for path in Path(os.environ["UKRYTIE_DELETION_LEDGER"]).glob("*.json"):
            record = json.loads(path.read_bytes())
            restored = db.get(User, record["id"])
            if record["state"] == "purged" and restored:
                raise ValueError("Удалённый аккаунт остался в копии")
            if record["state"] == "pending" and restored and restored.status != "deletion_pending":
                raise ValueError("Ожидающий удаления аккаунт открыт")
    print(json.dumps({"schema_revision": revision, "deletion_records": count, "pending_deliveries": pending,
                      "decrypted_account_sample": bool(user), "decrypted_message_sample": bool(item),
                      "external_delivery_started": False}))


def drill_pg(args, dump, ledger, env):
    name = "ukrytie-restore-" + uuid.uuid4().hex[:16]
    subprocess.run(["docker", "run", "--pull=never", "--detach", "--name", name,
        "--network", "none", "--tmpfs", "/var/lib/postgresql/data:rw,size=768m",
        "-e", "POSTGRES_HOST_AUTH_METHOD=trust", "-e", "POSTGRES_DB=drill", "postgres:16-alpine"],
        check=True, stdout=subprocess.DEVNULL)
    try:
        for _ in range(60):
            ready = subprocess.run(["docker", "exec", name, "pg_isready", "-h", "127.0.0.1",
                "-U", "postgres", "-d", "drill"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            if ready.returncode == 0:
                break
            time.sleep(1)
        else:
            raise RuntimeError("Временная PostgreSQL не запустилась за минуту")
        with dump.open("rb") as source:
            subprocess.run(["docker", "exec", "-i", name, "pg_restore", "-U", "postgres", "-d", "drill",
                "--single-transaction", "--no-owner", "--no-acl"], stdin=source, check=True)
        container_env = {**env, "UKRYTIE_DATABASE_URL": "postgresql+psycopg://postgres@127.0.0.1:5432/drill",
            "UKRYTIE_DATA_DIR": "/tmp/dev-restore", "UKRYTIE_DELETION_LEDGER": "/tmp/drill-ledger",
            "UKRYTIE_DRILL_PG": "1"}
        flags = []
        for key in ("UKRYTIE_MASTER_KEY", "UKRYTIE_DATABASE_URL", "UKRYTIE_DATA_DIR", "UKRYTIE_DELETION_LEDGER",
                    "UKRYTIE_DRILL_PG", "UKRYTIE_PAUSE_OUTBOUND", "UKRYTIE_PAUSE_INBOUND", "ROBOKASSA_MODE"):
            flags.extend(["-e", key])
        records = [json.loads(p.read_bytes()) for p in ledger.glob("*.json")]
        run = subprocess.run(["docker", "run", "-i", "--rm", "--pull=never", "--network", "container:" + name,
            "--mount", "type=bind,source=" + str(Path(__file__).resolve()) + ",target=/tmp/snapshot.py,readonly",
            *flags, args.app_image, "python", "/tmp/snapshot.py", "_replay"], env=container_env,
            input=canonical(records), stdout=subprocess.PIPE, check=True)
        return json.loads(run.stdout)
    finally:
        subprocess.run(["docker", "rm", "-f", "-v", name], check=True, stdout=subprocess.DEVNULL)


def drill(args):
    begun = time.monotonic()
    # Refuse even an empty pre-existing directory; no live data volume or DSN is an input.
    args.into.mkdir(mode=0o700, parents=False, exist_ok=False)
    with tempfile.TemporaryDirectory(dir=args.into) as temp:
        folder = Path(temp)
        meta, dump = decrypt(args, folder)
        ledger = folder / "ledger"
        ledger.mkdir(mode=0o700)
        master = keyfile(args.master_key)
        verified_index(args, master, meta, ledger)
        env = {**os.environ, "UKRYTIE_MASTER_KEY": base64.b64encode(master).decode(),
            "UKRYTIE_PAUSE_OUTBOUND": "1", "UKRYTIE_PAUSE_INBOUND": "1", "ROBOKASSA_MODE": "off",
            "UKRYTIE_ENV": "development", "UKRYTIE_PUBLIC_URL": "http://localhost:5173",
            "UKRYTIE_DATA_DIR": str(folder), "UKRYTIE_DELETION_LEDGER": str(ledger), "UKRYTIE_DRILL_PG": "0"}
        if meta["engine"] == "sqlite":
            exclusive(folder / "drill.marker", b"temporary restore")
            env["UKRYTIE_DATABASE_URL"] = "sqlite:///" + dump.resolve().as_posix()
            outcome = subprocess.run([sys.executable, str(Path(__file__).resolve()), "_replay"],
                cwd=ROOT / "server", env=env, stdout=subprocess.PIPE, check=True)
            report = json.loads(outcome.stdout)
        elif meta["engine"] == "postgres" and args.app_image:
            report = drill_pg(args, dump, ledger, env)
        else:
            raise ValueError("Для PostgreSQL нужен уже собранный локальный образ --app-image")
    report.update({"engine": meta["engine"], "snapshot_started_at": meta["started_at"],
                   "verified_at": int(time.time()), "restore_seconds": round(time.monotonic() - begun, 3)})
    exclusive(args.into / "report.json", json.dumps(report, indent=2).encode())
    print(json.dumps(report, ensure_ascii=False))


def main():
    parser = argparse.ArgumentParser(description="Снимки и изолированные восстановления стенда Укрытия")
    subs = parser.add_subparsers(dest="action", required=True)
    key = subs.add_parser("init-key", help="Создать независимый ключ шифрования резервных копий")
    key.add_argument("--out", type=Path, required=True)
    snap = subs.add_parser("snapshot")
    source = snap.add_mutually_exclusive_group(required=True)
    source.add_argument("--sqlite", type=Path)
    source.add_argument("--compose-project")
    snap.add_argument("--out", type=Path, required=True)
    chk = subs.add_parser("checkpoint")
    chk.add_argument("--out", type=Path, required=True)
    restore = subs.add_parser("drill")
    restore.add_argument("--snapshot", type=Path, required=True)
    restore.add_argument("--checkpoint", type=Path, required=True)
    restore.add_argument("--into", type=Path, required=True)
    restore.add_argument("--app-image")
    for child in (snap, restore):
        child.add_argument("--backup-key", type=Path, required=True)
    for child in (snap, restore, chk):
        child.add_argument("--master-key", type=Path, required=True)
        child.add_argument("--ledger", type=Path, required=True)
    args = parser.parse_args()
    if args.action == "init-key":
        exclusive(args.out, secrets.token_bytes(32))
    elif args.action == "snapshot":
        snapshot(args)
    elif args.action == "checkpoint":
        checkpoint(args)
    else:
        drill(args)


if __name__ == "__main__":
    if sys.argv[1:] == ["_replay"]:
        replay()
    else:
        main()
