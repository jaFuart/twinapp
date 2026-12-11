"""Order new inbox deliveries and scope mobile notification access to a device."""
from alembic import op
import sqlalchemy as sa

revision = "0009_mobile_notifications"
down_revision = "0008_mail_receipt_order"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("users", sa.Column("inbox_sequence", sa.BigInteger(), nullable=False, server_default="0"))
    op.add_column("sessions", sa.Column("notification_digest", sa.String(64), nullable=True))
    op.add_column("sessions", sa.Column("notification_floor", sa.BigInteger(), nullable=True))
    # Existing messages precede every subscription and intentionally retain a NULL sequence.
    op.add_column("messages", sa.Column("inbox_sequence", sa.BigInteger(), nullable=True))
    token = sa.text("notification_digest IS NOT NULL")
    ordered = sa.text("inbox_sequence IS NOT NULL")
    op.create_index("ux_sessions_notification_token", "sessions", ["notification_digest"], unique=True,
                    postgresql_where=token, sqlite_where=token)
    op.create_index("ux_messages_inbox_sequence", "messages", ["user_id", "inbox_sequence"], unique=True,
                    postgresql_where=ordered, sqlite_where=ordered)


def downgrade():
    op.drop_index("ux_messages_inbox_sequence", table_name="messages")
    op.drop_index("ux_sessions_notification_token", table_name="sessions")
    op.drop_column("messages", "inbox_sequence")
    op.drop_column("sessions", "notification_floor")
    op.drop_column("sessions", "notification_digest")
    op.drop_column("users", "inbox_sequence")
