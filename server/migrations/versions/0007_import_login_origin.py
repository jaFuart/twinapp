"""Preserve the exact web origin of imported logins independently of email routing."""
from alembic import op
import sqlalchemy as sa

revision = "0007_import_login_origin"
down_revision = "0006_contact_shares"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("identities", sa.Column("login_origin", sa.String(280), nullable=True))


def downgrade():
    op.drop_column("identities", "login_origin")
