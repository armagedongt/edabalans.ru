"""Store editorial posts and drafts owned by messaging.telegram.engine.

This revision leaves the live sequence and delivery tables untouched.
"""
from alembic import op
import sqlalchemy as sa


revision = "20261215_0058"
down_revision = "20261209_0057"
branch_labels = None
depends_on = None


def _revision_columns():
    return (
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(80), nullable=True),
        sa.Column("active", sa.JSON(), nullable=True),
        sa.Column("previous", sa.JSON(), nullable=True),
    )


def upgrade() -> None:
    op.create_table(
        "tg_editor_pilot_posts",
        sa.Column("channel_id", sa.String(24), primary_key=True),
        sa.Column("message_id", sa.BigInteger(), primary_key=True, autoincrement=False),
        sa.Column("revision", sa.BigInteger(), nullable=False),
        sa.Column("source", sa.JSON(), nullable=False),
    )
    op.create_table(
        "tg_editor_pilot_publication",
        sa.Column("id", sa.Integer(), primary_key=True),
        *_revision_columns(),
    )
    op.create_table(
        "tg_editor_pilot_chains",
        sa.Column("code", sa.String(32), primary_key=True),
        sa.Column("name", sa.String(80), nullable=False),
    )
    op.create_table(
        "tg_editor_pilot_chain_steps",
        sa.Column("chain_code", sa.String(32), sa.ForeignKey("tg_editor_pilot_chains.code"), primary_key=True),
        sa.Column("position", sa.Integer(), primary_key=True),
        *_revision_columns(),
    )


def downgrade() -> None:
    op.drop_table("tg_editor_pilot_chain_steps")
    op.drop_table("tg_editor_pilot_chains")
    op.drop_table("tg_editor_pilot_publication")
    op.drop_table("tg_editor_pilot_posts")
