"""Store each identity's credentials in one encrypted envelope."""
from alembic import op
import sqlalchemy as sa


revision = "0004_identity_vault"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "identity_vaults",
        sa.Column("identity_id", sa.String(36), sa.ForeignKey("identities.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("contents", sa.Text(), nullable=False),
    )


def downgrade():
    op.drop_table("identity_vaults")

