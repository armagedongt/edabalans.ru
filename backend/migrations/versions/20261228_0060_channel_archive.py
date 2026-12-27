"""Keep source revisions of the public Telegram channel."""

import sqlalchemy as sa
from alembic import op

revision = "20261228_0060"
down_revision = "20261220_0059"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "tg_channel_archive_revisions",
        sa.Column("channel_id", sa.String(24), primary_key=True),
        sa.Column("message_id", sa.BigInteger(), primary_key=True, autoincrement=False),
        sa.Column("revision", sa.BigInteger(), primary_key=True, autoincrement=False),
        sa.Column("event_time", sa.BigInteger(), nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("source", sa.JSON(), nullable=False),
        sa.Column("search_text", sa.Text(), nullable=False),
    )


def downgrade():
    op.drop_table("tg_channel_archive_revisions")
