from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text

from app import db as database, schema_version
from app.core import now, uid


def test_upgrades_old_parking_grants_in_place_and_guards_downgrade(tmp_path, monkeypatch):
    root = Path(__file__).resolve().parents[1]
    engine = create_engine("sqlite:///" + (tmp_path / "device.db").as_posix())
    monkeypatch.setattr(database, "engine", engine)
    config = Config(str(root / "alembic.ini"))
    config.set_main_option("script_location", str(root / "migrations"))
    try:
        command.upgrade(config, "0014_parking")
        stamp = now()
        phone = uid()
        with engine.begin() as db:
            db.execute(text("INSERT INTO parking_grants(device_id, token_digest) VALUES(:phone,:old)"),
                       {"phone":phone, "old":"a"*64})
        command.upgrade(config, "head")
        with engine.begin() as db:
            assert db.scalar(text("select version_num from alembic_version")) == schema_version.HEAD
            item = db.execute(text("select token_digest, expires_at, push_token from parking_grants")).one()
            assert tuple(item) == ("a"*64, None, None)
            db.execute(text("update parking_grants set expires_at=:stamp"), {"stamp":stamp+50})
        with pytest.raises(RuntimeError, match="parking push"):
            command.downgrade(config, "0014_parking")
        assert "mobile_logins" in inspect(engine).get_table_names()
        with engine.begin() as db:
            db.execute(text("update parking_grants set expires_at=NULL"))
            db.execute(text("insert into mobile_logins(device_id,credential_id,public_key,expires_at) "
                            "values(:phone,:credential,:key,:stamp)"),
                       {"phone":phone, "credential":"a"*43, "key":"test", "stamp":stamp+50})
        with pytest.raises(RuntimeError, match="Android sign-in"):
            command.downgrade(config, "0014_parking")
        with engine.begin() as db:
            db.execute(text("delete from mobile_logins"))
        command.downgrade(config, "0014_parking")
        assert "mobile_logins" not in inspect(engine).get_table_names()
        assert "parking_push" not in inspect(engine).get_table_names()
        with engine.begin() as db:
            assert db.scalar(text("select token_digest from parking_grants")) == "a"*64
        command.upgrade(config, "head")
    finally:
        engine.dispose()
