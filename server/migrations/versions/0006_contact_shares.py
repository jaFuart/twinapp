"""Expiring contact shares with field-selected encrypted snapshots."""
from alembic import op
import sqlalchemy as sa

revision = "0006_contact_shares"
down_revision = "0005_phone_lab"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "contact_shares",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("identity_id", sa.String(36), sa.ForeignKey("identities.id", ondelete="CASCADE"), nullable=False),
        sa.Column("token_digest", sa.String(64), unique=True, nullable=False),
        sa.Column("field_names", sa.String(32), nullable=False),
        sa.Column("snapshot", sa.Text(), nullable=False),
        sa.Column("created_at", sa.BigInteger(), nullable=False),
        sa.Column("expires_at", sa.BigInteger(), nullable=False),
    )
    op.create_index("ix_contact_shares_identity_id", "contact_shares", ["identity_id"])
    op.create_index("ix_contact_shares_expires_at", "contact_shares", ["expires_at"])


def downgrade():
    op.drop_table("contact_shares")
