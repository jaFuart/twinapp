"""Record the public fingerprint of each account's client-side vault key."""
from alembic import op
import sqlalchemy as sa

revision = "0011_client_vault"
down_revision = "0010_android_autofill"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("users", sa.Column("vault_key_id", sa.String(43), nullable=True))


def downgrade():
    if op.get_bind().scalar(sa.text("SELECT COUNT(*) FROM users WHERE vault_key_id IS NOT NULL")):
        raise RuntimeError("The old server cannot read client-encrypted password histories.")
    op.drop_column("users", "vault_key_id")
