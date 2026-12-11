"""Reproduce the encrypted SQLite restore drill with synthetic data and no network."""
import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "infra" / "snapshot.py"


def test_encrypted_restore(tmp_path):
    source, master, key = (tmp_path / name for name in ("source.sqlite", "dev.key", "backup.key"))
    ledger = tmp_path / "ledger"
    ledger.mkdir()
    env = {**os.environ, "UKRYTIE_DATA_DIR": str(tmp_path),
           "UKRYTIE_DATABASE_URL": "sqlite:///" + source.as_posix(), "UKRYTIE_DELETION_LEDGER": str(ledger),
           "UKRYTIE_ENV": "development", "UKRYTIE_PUBLIC_URL": "http://localhost:5173",
           "PYTHONDONTWRITEBYTECODE": "1"}
    env.pop("UKRYTIE_MASTER_KEY", None)
    master.write_bytes(os.urandom(32))

    def python(*command, success=True):
        run = subprocess.run([sys.executable, *map(str, command)], cwd=ROOT / "server", env=env,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        assert (run.returncode == 0) == success, run.stderr
        return run.stdout

    python("-m", "alembic", "upgrade", "head")
    python("-c", """
from app.core import digest, now, seal
from app.db import SessionLocal
from app.models import User
with SessionLocal.begin() as db:
    for suffix in ('1','2'):
        account = '00000000-0000-4000-8000-00000000000' + suffix
        email = suffix + '@local.test'
        db.add(User(id=account, email=seal(email,'user:'+account+':email'), email_digest=digest(email),
                    password_hash='unusable', verified_at=now()))
""")
    python(CLI, "init-key", "--out", key)
    blob = tmp_path / "snapshot.ukb"
    common = ("--master-key", master, "--ledger", ledger)
    python(CLI, "snapshot", "--sqlite", source, "--out", blob, "--backup-key", key, *common)
    snapshot_bytes = blob.read_bytes()
    assert b"SQLite format" not in snapshot_bytes
    python(CLI, "snapshot", "--sqlite", source, "--out", blob, "--backup-key", key, *common, success=False)
    python("-c", """
from app.dataops import write_ledger, purge_owner
from app.core import now
from app.db import SessionLocal
account = '00000000-0000-4000-8000-000000000001'
with SessionLocal.begin() as db:
    write_ledger(account, 'purged', now(), [])
    purge_owner(db, account, [])
""")
    checkpoint = tmp_path / "control.json"
    python(CLI, "checkpoint", "--out", checkpoint, *common)
    cmd = ["drill", "--checkpoint", checkpoint, "--backup-key", key, *common]
    into = tmp_path / "first-drill"
    report = json.loads(python(CLI, *cmd, "--snapshot", blob, "--into", into))
    assert report["deletion_records"] == 1 and report["decrypted_account_sample"]
    assert report["external_delivery_started"] is False
    assert [p.name for p in into.iterdir()] == ["report.json"]
    python(CLI, *cmd, "--snapshot", blob, "--into", into, success=False)
    altered = tmp_path / "altered.ukb"
    altered.write_bytes(snapshot_bytes[:-1] + bytes([snapshot_bytes[-1] ^ 1]))
    python(CLI, *cmd, "--snapshot", altered, "--into", tmp_path / "bad-ciphertext", success=False)
    wrong = tmp_path / "wrong-master.key"
    wrong.write_bytes(os.urandom(32))
    python(CLI, *cmd, "--master-key", wrong, "--snapshot", blob, "--into", tmp_path / "bad-master", success=False)
    next(ledger.glob("*.json")).rename(tmp_path / "withheld.json")
    python(CLI, *cmd, "--snapshot", blob, "--into", tmp_path / "missing-ledger", success=False)
    with sqlite3.connect(source) as db:
        assert db.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 1
