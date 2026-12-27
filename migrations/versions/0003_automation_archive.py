"""Keep legacy test records while preventing automation replay."""

from alembic import op
import sqlalchemy as sa

revision = "0003_automation_archive"
down_revision = "0002_email_delivery_claim"
branch_labels = None
depends_on = None


def upgrade():
    for table in ("appointments", "outbound_emails"):
        op.add_column(
            table,
            sa.Column(
                "automation_archived_at", sa.DateTime(timezone=True), nullable=True
            ),
        )
        op.add_column(
            table, sa.Column("automation_archive_reason", sa.String(255), nullable=True)
        )


def downgrade():
    raise RuntimeError(
        "Removing archive flags could replay historical tests; use a reviewed recovery plan."
    )
