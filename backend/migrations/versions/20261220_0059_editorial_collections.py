"""Editorial collections and preferred immutable content revisions."""

from alembic import op
import sqlalchemy as sa

revision = "20261220_0059"
down_revision = "20261215_0058"
branch_labels = None
depends_on = None


def _id():
    return sa.Column("id", sa.Uuid(), primary_key=True, server_default=sa.text("gen_random_uuid()"))


def _targets():
    return (
        sa.Column("family_id", sa.Uuid(), sa.ForeignKey("content_families.id", ondelete="CASCADE")),
        sa.Column("item_id", sa.Uuid(), sa.ForeignKey("content_items.id", ondelete="CASCADE")),
    )


def upgrade():
    op.add_column(
        "content_items", sa.Column("editorial_note", sa.Text(), nullable=False, server_default=sa.text("''"))
    )
    op.create_table(
        "content_editorial_collections",
        _id(),
        sa.Column("key", sa.String(100), unique=True, nullable=False),
        sa.Column("title", sa.String(255), nullable=False),
        sa.Column("parent_id", sa.Uuid(), sa.ForeignKey("content_editorial_collections.id", ondelete="RESTRICT")),
    )
    op.create_table(
        "content_editorial_memberships",
        _id(),
        sa.Column("collection_id", sa.Uuid(), sa.ForeignKey("content_editorial_collections.id", ondelete="CASCADE"), nullable=False),
        *_targets(),
        sa.Column("note", sa.Text(), nullable=False),
        sa.CheckConstraint("(family_id IS NULL) <> (item_id IS NULL)", name="ck_editorial_member_target"),
        sa.UniqueConstraint("collection_id", "family_id", name="uq_editorial_member_family"),
        sa.UniqueConstraint("collection_id", "item_id", name="uq_editorial_member_item"),
    )
    op.create_table(
        "content_editorial_preferences",
        _id(),
        *_targets(),
        sa.Column("destination", sa.String(32), nullable=False),
        sa.Column("version_id", sa.Uuid(), sa.ForeignKey("content_item_versions.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("note", sa.Text(), nullable=False),
        sa.CheckConstraint("(family_id IS NULL) <> (item_id IS NULL)", name="ck_editorial_preference_target"),
        sa.UniqueConstraint("family_id", "destination", name="uq_editorial_preference_family"),
        sa.UniqueConstraint("item_id", "destination", name="uq_editorial_preference_item"),
    )


def downgrade():
    op.drop_table("content_editorial_preferences")
    op.drop_table("content_editorial_memberships")
    op.drop_table("content_editorial_collections")
    op.drop_column("content_items", "editorial_note")
