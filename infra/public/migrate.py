"""Complete the platform migrations before granting MX its read-only view."""
from alembic import command
from alembic.config import Config
from sqlalchemy import text
from app.db import engine

command.upgrade(Config("alembic.ini"), "head")
with engine.begin() as connection:
    connection.execute(text("""
        CREATE OR REPLACE VIEW mx_active_aliases AS
        SELECT i.address FROM identities i JOIN users u ON i.user_id = u.id
        WHERE i.state = 'active' AND u.status = 'active' AND u.verified_at IS NOT NULL
    """))
    connection.execute(text("GRANT SELECT ON mx_active_aliases TO mail_lookup"))

    connection.execute(text("""
        CREATE OR REPLACE VIEW mx_active_returns AS
        SELECT return_hash FROM deliveries
        WHERE return_hash IS NOT NULL
          AND state IN ('submitting', 'unknown_after_submit', 'accepted_by_provider')
          AND created_at > EXTRACT(EPOCH FROM CURRENT_TIMESTAMP)::bigint - 604800
    """))
    connection.execute(text("GRANT SELECT ON mx_active_returns TO mail_lookup"))
