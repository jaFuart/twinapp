"""Run the actual migration on a fresh isolated database and guard against data loss."""
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect
from sqlalchemy.orm import Session

from app import db
from app.core import digest, uid, now, seal
from app.models import Reminder, User
from app.schema_version import HEAD


def test_upgrade_preserves_account_and_rejects_lossy_downgrade(monkeypatch, tmp_path):
    root = Path(__file__).resolve().parents[1]
    engine = create_engine("sqlite:///" + (tmp_path / "upgrade.db").as_posix())
    monkeypatch.setattr(db, "engine", engine)
    config = Config(str(root / "alembic.ini"))
    config.set_main_option("script_location", str(root / "migrations"))
    try:
        command.upgrade(config, HEAD)
        command.check(config)
        command.downgrade(config, "0012_return_paths")
        assert "sender_rules" not in inspect(engine).get_table_names()
        command.upgrade(config, HEAD)
        owner = uid()
        with Session(engine) as session:
            addr = owner + "@local.test"
            session.add(User(id=owner, email=seal(addr, f"user:{owner}:email"),
                             email_digest=digest(addr), password_hash="disabled-test", verified_at=now()))
            session.commit()
            assert not session.get(User, owner).private_vault
            schedule = Reminder(user_id=owner, details="preserve-this")
            session.add(schedule)
            session.commit()
            key = schedule.id
        with pytest.raises(RuntimeError, match="Refusing to discard"):
            command.downgrade(config, "0012_return_paths")
        with Session(engine) as session:
            assert session.get(Reminder, key).details == "preserve-this"
            session.delete(session.get(Reminder, key))
            session.get(User, owner).private_vault = True
            session.commit()
        with pytest.raises(RuntimeError, match="Refusing to discard"):
            command.downgrade(config, "0012_return_paths")
        with Session(engine) as session:
            user = session.get(User, owner)
            user.private_vault = False
            user.private_login_used = True
            session.commit()
        with pytest.raises(RuntimeError, match="Refusing to discard"):
            command.downgrade(config, "0012_return_paths")
        assert "sender_rules" in inspect(engine).get_table_names()
        command.check(config)
    finally:
        engine.dispose()
