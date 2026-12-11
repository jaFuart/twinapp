"""Distinguish SMTP deliveries before and after the start of a browser registration."""
from alembic import op
import sqlalchemy as sa

revision = "0008_mail_receipt_order"
down_revision = "0007_import_login_origin"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("mail_receipts", sa.Column("received_ns", sa.BigInteger(), nullable=True))
    op.add_column("mail_receipts", sa.Column("envelope_from_aligned", sa.Boolean(), nullable=True))


def downgrade():
    op.drop_column("mail_receipts", "envelope_from_aligned")
    op.drop_column("mail_receipts", "received_ns")
