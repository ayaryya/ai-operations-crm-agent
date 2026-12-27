"""Fence duplicate calendar webhook execution per dispatch attempt."""

from alembic import op
import sqlalchemy as sa

revision = "0004_calendar_delivery_claim"
down_revision = "0003_automation_archive"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "appointments",
        sa.Column(
            "calendar_delivery_claimed_at", sa.DateTime(timezone=True), nullable=True
        ),
    )


def downgrade():
    raise RuntimeError("Removing provider claims can allow duplicate execution.")
