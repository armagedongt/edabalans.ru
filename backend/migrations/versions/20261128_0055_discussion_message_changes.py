"""Add optional edit and removal timestamps without rewriting existing messages."""
from alembic import op
import sqlalchemy as sa

revision = "20261128_0055"
down_revision = "20261128_0054"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("masterclass_discussion_posts", sa.Column("edited_at", sa.DateTime(timezone=True)))
    op.add_column("masterclass_discussion_posts", sa.Column("removed_at", sa.DateTime(timezone=True)))


def downgrade():
    op.drop_column("masterclass_discussion_posts", "removed_at")
    op.drop_column("masterclass_discussion_posts", "edited_at")
