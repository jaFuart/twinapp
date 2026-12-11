import os
from collections.abc import Generator

from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from .core import LOCAL_DIR, PRODUCTION


class Base(DeclarativeBase):
    pass


DATABASE_URL = os.getenv("UKRYTIE_DATABASE_URL") or os.getenv("DATABASE_URL")
if not DATABASE_URL:
    if PRODUCTION:
        raise RuntimeError("Для production требуется UKRYTIE_DATABASE_URL с PostgreSQL")
    LOCAL_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
    DATABASE_URL = "sqlite:///" + (LOCAL_DIR / "ukrytie.sqlite3").as_posix()
if PRODUCTION and not DATABASE_URL.startswith("postgresql"):
    raise RuntimeError("Для production требуется PostgreSQL")
engine = create_engine(DATABASE_URL, pool_pre_ping=True, hide_parameters=True)
if engine.dialect.name == "sqlite":
    @event.listens_for(engine, "connect")
    def sqlite_settings(connection, _):
        connection.isolation_level = None
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute("PRAGMA busy_timeout=10000")

    @event.listens_for(engine, "begin")
    def sqlite_transaction(connection):
        # A local instance serializes writes, including the read/check/write quota transaction.
        connection.exec_driver_sql("BEGIN IMMEDIATE")

SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


def get_db() -> Generator[Session, None, None]:
    with SessionLocal() as db:
        yield db
