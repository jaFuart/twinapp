"""User-confirmed Android sign-in with a revocable per-device public key."""
from alembic import op
import sqlalchemy as sa

revision = "0016_android_login"
down_revision = "0015_parking_push"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("mobile_logins",
        sa.Column("device_id", sa.String(36), sa.ForeignKey("sessions.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("credential_id", sa.String(43), unique=True, nullable=False),
        sa.Column("public_key", sa.String(180), nullable=False),
        sa.Column("expires_at", sa.Integer(), nullable=False),
        sa.Column("pending_digest", sa.String(64)),
        sa.Column("pending_until", sa.Integer()))
    op.create_index("ix_mobile_logins_expires_at", "mobile_logins", ["expires_at"])


def downgrade():
    db = op.get_bind()
    if db.dialect.name == "postgresql":
        db.execute(sa.text("LOCK TABLE mobile_logins IN ACCESS EXCLUSIVE MODE"))
    if db.scalar(sa.text("SELECT EXISTS(SELECT 1 FROM mobile_logins)")):
        raise RuntimeError("Refusing to discard Android sign-in keys")
    op.drop_table("mobile_logins")
