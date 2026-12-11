"""Persist the local phone simulator independently of operator subscriptions."""
from alembic import op
import sqlalchemy as sa


revision = "0005_phone_lab"
down_revision = "0004_identity_vault"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "lab_phone_lines",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("identity_id", sa.String(36), sa.ForeignKey("identities.id", ondelete="CASCADE"), nullable=False, unique=True),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
    )
    op.create_table(
        "lab_phone_events",
        sa.Column("line_id", sa.Integer(), sa.ForeignKey("lab_phone_lines.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("seq", sa.Integer(), primary_key=True),
        sa.Column("kind", sa.String(8), nullable=False),
        sa.Column("direction", sa.String(8), nullable=False),
        sa.Column("state", sa.String(16), nullable=False),
        sa.Column("body", sa.Text()),
        sa.Column("created_at", sa.Integer(), nullable=False),
        sa.Column("answered_at", sa.Integer()),
        sa.Column("ended_at", sa.Integer()),
    )


def downgrade():
    op.drop_table("lab_phone_events")
    op.drop_table("lab_phone_lines")

