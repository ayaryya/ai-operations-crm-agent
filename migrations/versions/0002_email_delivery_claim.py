"""Persist n8n provider-delivery claims to reject duplicate webhook execution."""

from alembic import op
import sqlalchemy as sa

revision = "0002_email_delivery_claim"
down_revision = "0001_baseline"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "outbound_emails",
        sa.Column("delivery_claimed_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade():
    raise RuntimeError(
        "Removing delivery claims could re-enable duplicate sends; use a reviewed recovery plan."
    )
