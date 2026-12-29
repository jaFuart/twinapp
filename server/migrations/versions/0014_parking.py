"""Short-lived parking conversations and revocable per-device alert grants."""
from alembic import op
import sqlalchemy as sa

revision = "0014_parking"
down_revision = "0013_twin_workspace"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("parking_cards",
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("code_digest", sa.String(64), unique=True, nullable=False),
        sa.Column("code", sa.Text, nullable=False),
        sa.Column("version", sa.Integer, nullable=False),
        sa.Column("live", sa.Boolean, nullable=False))
    op.create_table("parking_signals",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("parking_cards.user_id", ondelete="CASCADE"),
                  nullable=False, index=True),
        sa.Column("guest_digest", sa.String(64), unique=True, nullable=False),
        sa.Column("reason", sa.String(12), nullable=False),
        sa.Column("answer", sa.Integer),
        sa.Column("closed", sa.Boolean, nullable=False),
        sa.Column("created_at", sa.Integer, nullable=False),
        sa.Column("expires_at", sa.Integer, nullable=False, index=True))
    op.create_table("parking_grants",
        sa.Column("device_id", sa.String(36), sa.ForeignKey("sessions.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("token_digest", sa.String(64), unique=True, nullable=False))


def downgrade():
    db = op.get_bind()
    if db.dialect.name == "postgresql":
        db.execute(sa.text("LOCK TABLE parking_cards, parking_signals, parking_grants IN ACCESS EXCLUSIVE MODE"))
    if db.scalar(sa.text("SELECT EXISTS(SELECT 1 FROM parking_cards) OR EXISTS(SELECT 1 FROM parking_grants)")):
        raise RuntimeError("Refusing to discard parking cards or device grants")
    for table in ("parking_grants", "parking_signals", "parking_cards"):
        op.drop_table(table)
