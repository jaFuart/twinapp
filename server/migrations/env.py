from alembic import context

from app import admin, billing, dataops, mail_models, models, phone_lab, sharing, vault
from app.db import Base, engine

if context.is_offline_mode():
    context.configure(url=engine.url.render_as_string(hide_password=False),
                      target_metadata=Base.metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()
else:
    # Keep multi-revision downgrades atomic if an earlier revision refuses data loss.
    # SQLite's legacy driver otherwise commits DDL before the first DML statement.
    with engine.begin() as connection:
        if connection.dialect.name == "sqlite" and not connection.connection.driver_connection.in_transaction:
            connection.exec_driver_sql("BEGIN IMMEDIATE")
        context.configure(connection=connection, target_metadata=Base.metadata)
        with context.begin_transaction():
            context.run_migrations()
