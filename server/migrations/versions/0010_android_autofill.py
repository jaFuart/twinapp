"""Bind an Android application and signing certificate to an identity."""
from alembic import op
import sqlalchemy as sa

revision = "0010_android_autofill"
down_revision = "0009_mobile_notifications"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("sessions", sa.Column("autofill_login_at", sa.Integer(), nullable=True))
    op.create_table(
        "android_autofill_bindings",
        sa.Column("identity_id", sa.String(36), sa.ForeignKey("identities.id", ondelete="CASCADE"), nullable=False),
        sa.Column("package_name", sa.String(255), nullable=False),
        sa.Column("cert_sha256", sa.String(64), nullable=False),
        sa.PrimaryKeyConstraint("identity_id", "package_name", "cert_sha256"),
    )


def downgrade():
    op.drop_table("android_autofill_bindings")
    op.drop_column("sessions", "autofill_login_at")
