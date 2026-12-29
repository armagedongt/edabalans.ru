"""Keep playback duration by player presentation."""

import sqlalchemy as sa
from alembic import op

revision = "20261228_0061"
down_revision = "20261228_0060"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("public_video_views", sa.Column("inline_ms", sa.Integer(), nullable=True))
    op.add_column("public_video_views", sa.Column("mini_ms", sa.Integer(), nullable=True))


def downgrade():
    op.drop_column("public_video_views", "mini_ms")
    op.drop_column("public_video_views", "inline_ms")
