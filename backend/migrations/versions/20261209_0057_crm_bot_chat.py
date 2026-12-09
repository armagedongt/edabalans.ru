"""Track editable CRM bot messages and the last confirmed edit."""

from alembic import op
import sqlalchemy as sa


revision = "20261209_0057"
down_revision = "20261203_0056"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Earlier receipts have no reliable CRM composer metadata and remain readable with NULL.
    op.add_column("tg_manual_messages", sa.Column("crm_format", sa.String(16), nullable=True))
    op.add_column("tg_manual_messages", sa.Column("edited_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("tg_manual_messages", "edited_at")
    op.drop_column("tg_manual_messages", "crm_format")
