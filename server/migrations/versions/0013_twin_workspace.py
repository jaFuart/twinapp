"""Add independent organization, mail, calendar and private vault metadata."""
from alembic import op
import sqlalchemy as sa

revision = "0013_twin_workspace"
down_revision = "0012_return_paths"
branch_labels = None
depends_on = None


def identifier():
    return sa.Column("id", sa.String(36), primary_key=True)


def reference(name, table, ondelete="CASCADE"):
    return sa.Column(name, sa.String(36), sa.ForeignKey(f"{table}.id", ondelete=ondelete),
                     nullable=ondelete == "SET NULL", index=True)


def upgrade():
    op.add_column("users", sa.Column("private_vault", sa.Boolean, nullable=False, server_default=sa.false()))
    op.add_column("users", sa.Column("private_login_used", sa.Boolean, nullable=False, server_default=sa.false()))
    # Expire only snapshots which may contain a retired alias's legacy note.
    op.execute(sa.text("""
        DELETE FROM account_exports WHERE user_id IN
        (SELECT user_id FROM identities WHERE state = 'tombstoned' AND note <> '')
    """))
    for name in ("starred", "screen_senders"):
        op.add_column("identities", sa.Column(name, sa.Boolean, nullable=False, server_default=sa.false()))
    op.add_column("identities", sa.Column("folder", sa.String(12), nullable=False, server_default="active"))
    op.add_column("identities", sa.Column("category", sa.String(40), nullable=False, server_default=""))
    op.add_column("identities", sa.Column("organizer_version", sa.Integer, nullable=False, server_default="0"))
    op.create_table("sender_rules", identifier(), reference("identity_id", "identities"),
                    sa.Column("sender_digest", sa.String(64), nullable=False),
                    sa.Column("sender", sa.Text, nullable=False),
                    sa.Column("silent", sa.Boolean, nullable=False),
                    sa.Column("created_at", sa.Integer, nullable=False),
                    sa.UniqueConstraint("identity_id", "sender_digest"))
    op.create_table("mail_attachments", identifier(), reference("message_id", "messages"),
                    sa.Column("filename", sa.Text, nullable=False),
                    sa.Column("mime", sa.String(120), nullable=False),
                    sa.Column("size", sa.Integer, nullable=False),
                    sa.Column("content", sa.Text, nullable=False))
    op.create_table("renewal_reminders", identifier(), reference("user_id", "users"),
                    reference("identity_id", "identities", "SET NULL"),
                    sa.Column("version", sa.Integer, nullable=False),
                    sa.Column("details", sa.Text, nullable=False),
                    sa.Column("created_at", sa.Integer, nullable=False))


def downgrade():
    db = op.get_bind()
    if db.dialect.name == "postgresql":
        db.execute(sa.text("LOCK TABLE users, identities, sender_rules, mail_attachments, renewal_reminders "
                           "IN ACCESS EXCLUSIVE MODE"))
    in_use = db.scalar(sa.text("""
        SELECT EXISTS (SELECT 1 FROM users WHERE private_vault OR private_login_used)
            OR EXISTS (SELECT 1 FROM identities WHERE organizer_version > 0 OR screen_senders)
            OR EXISTS (SELECT 1 FROM renewal_reminders)
            OR EXISTS (SELECT 1 FROM mail_attachments)
            OR EXISTS (SELECT 1 FROM sender_rules)
            OR EXISTS (SELECT 1 FROM messages WHERE state = 'request')
    """))
    if in_use:
        raise RuntimeError("Refusing to discard workspace data or disable client-side encryption")
    for table in ("renewal_reminders", "mail_attachments", "sender_rules"):
        op.drop_table(table)
    for name in ("organizer_version", "category", "folder", "screen_senders", "starred"):
        op.drop_column("identities", name)
    op.drop_column("users", "private_login_used")
    op.drop_column("users", "private_vault")
