"""Opt-in parking access, push registration and a durable delivery queue."""
from alembic import op
import sqlalchemy as sa

revision = "0015_parking_push"
down_revision = "0014_parking"
branch_labels = None
depends_on = None


def upgrade():
    # Existing grants remain bound to the short-lived login until the phone opts in.
    op.add_column("parking_grants", sa.Column("expires_at", sa.Integer()))
    op.add_column("parking_grants", sa.Column("push_digest", sa.String(64)))
    op.add_column("parking_grants", sa.Column("push_token", sa.Text()))
    op.add_column("parking_grants", sa.Column("push_project", sa.String(64)))
    op.create_index("ix_parking_grants_expires_at", "parking_grants", ["expires_at"])
    op.create_index("ix_parking_grants_push_digest", "parking_grants", ["push_digest"], unique=True)
    op.create_table("parking_push",
        sa.Column("device_id", sa.String(36), sa.ForeignKey("parking_grants.device_id", ondelete="CASCADE"),
                  primary_key=True),
        sa.Column("signal_id", sa.String(36), sa.ForeignKey("parking_signals.id", ondelete="CASCADE"),
                  primary_key=True, index=True),
        sa.Column("due_at", sa.Integer(), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False))
    op.create_index("ix_parking_push_due_at", "parking_push", ["due_at"])
    op.create_table("parking_push_health", sa.Column("project", sa.String(64), primary_key=True),
                    sa.Column("last_seen_at", sa.Integer(), nullable=False))


def downgrade():
    db = op.get_bind()
    if db.dialect.name == "postgresql":
        db.execute(sa.text("LOCK TABLE parking_grants, parking_push IN ACCESS EXCLUSIVE MODE"))
    if db.scalar(sa.text("SELECT EXISTS(SELECT 1 FROM parking_grants WHERE expires_at IS NOT NULL "
                         "OR push_token IS NOT NULL) OR EXISTS(SELECT 1 FROM parking_push)")):
        raise RuntimeError("Refusing to discard parking push subscriptions")
    op.drop_table("parking_push_health")
    op.drop_table("parking_push")
    op.drop_index("ix_parking_grants_push_digest", table_name="parking_grants")
    op.drop_index("ix_parking_grants_expires_at", table_name="parking_grants")
    for column in ("push_project", "push_token", "push_digest", "expires_at"):
        op.drop_column("parking_grants", column)
