"""Read-only queue probe. Exit 0=within limits, 1=attention, 2=database unavailable."""
import argparse
import json
import os
import sqlite3
import time
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.exc import SQLAlchemyError

from .schema_version import HEAD


def database(path):
    if path is None:
        url = make_url(os.environ.get("UKRYTIE_DATABASE_URL") or os.environ.get("DATABASE_URL", ""))
        if url.get_backend_name() == "postgresql":
            return create_engine(url, hide_parameters=True, connect_args={"connect_timeout": 5})
        if url.get_backend_name() != "sqlite" or not url.database:
            raise ValueError("Unsupported database")
        path = Path(url.database)
    uri = path.resolve(strict=True).as_uri() + "?mode=ro"
    return create_engine("sqlite://", creator=lambda: sqlite3.connect(uri, uri=True, timeout=5))


def measure(engine):
    stamp = int(time.time())
    with engine.begin() as db:
        if engine.dialect.name == "postgresql":
            db.exec_driver_sql("SET TRANSACTION READ ONLY")
            db.exec_driver_sql("SET LOCAL statement_timeout = '5s'")
        else:
            db.exec_driver_sql("PRAGMA query_only=ON")
        revision = db.exec_driver_sql("SELECT version_num FROM alembic_version").scalar_one()
        spool, oldest = db.exec_driver_sql("SELECT COUNT(*), MIN(created_at) FROM mail_spool").one()
        waiting, first = db.exec_driver_sql(
            "SELECT COUNT(*), MIN(created_at) FROM deliveries WHERE state IN ('queued','deferred','submitting')").one()
        ambiguous, failed, bounced = db.exec_driver_sql("""
            SELECT COUNT(CASE WHEN state='unknown_after_submit' THEN 1 END),
                   COUNT(CASE WHEN state='failed' THEN 1 END),
                   COUNT(CASE WHEN state='bounced' THEN 1 END)
            FROM deliveries WHERE state IN ('unknown_after_submit','failed','bounced')
        """).one()
        pending = db.exec_driver_sql("SELECT COUNT(*) FROM billing_orders WHERE status='pending'").scalar_one()
    spool_age = max(0, stamp - oldest) if oldest is not None else 0
    delivery_age = max(0, stamp - first) if first is not None else 0
    alerts = []
    if revision != HEAD:
        alerts.append("schema_revision")
    if spool_age > 300:
        alerts.append("spool_over_5m")
    if delivery_age > 900:
        alerts.append("outbox_over_15m")
    if ambiguous:
        alerts.append("delivery_needs_reconciliation")
    if failed:
        alerts.append("failed_delivery")
    return {"status": "attention" if alerts else "ok", "checked_at": stamp, "alerts": alerts,
            "spool_count": spool, "spool_oldest_s": spool_age, "outbox_count": waiting,
            "outbox_oldest_s": delivery_age, "unknown_after_submit": ambiguous,
            "failed": failed, "bounced": bounced, "pending_orders": pending}


def main():
    parser = argparse.ArgumentParser(description="Состояние локальной очереди и БД в JSON")
    parser.add_argument("--sqlite", type=Path, help="Существующий файл локального стенда")
    args = parser.parse_args()
    try:
        engine = database(args.sqlite)
        try:
            data = measure(engine)
        finally:
            engine.dispose()
    except (OSError, ValueError, SQLAlchemyError):
        print(json.dumps({"status": "unavailable", "alerts": ["database_or_schema"]}))
        return 2
    print(json.dumps(data))
    return 1 if data["alerts"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
