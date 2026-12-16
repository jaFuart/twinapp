"""Index the opaque return path of messages handed to the dedicated sender."""
from alembic import op
import sqlalchemy as sa

revision = "0012_return_paths"
down_revision = "0011_client_vault"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("deliveries", sa.Column("return_hash", sa.String(64), nullable=True))
    op.create_index("ux_delivery_return_hash", "deliveries", ["return_hash"], unique=True,
                    postgresql_where=sa.text("return_hash IS NOT NULL"),
                    sqlite_where=sa.text("return_hash IS NOT NULL"))


def downgrade():
    if op.get_bind().dialect.name == "postgresql":
        op.execute("DROP VIEW IF EXISTS mx_active_returns")
    op.drop_index("ux_delivery_return_hash", table_name="deliveries")
    op.drop_column("deliveries", "return_hash")
