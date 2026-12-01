"""Create pending image deletions."""

from alembic import op
import sqlalchemy as sa

revision = "4f0d8b2c6a91"
down_revision = "e7fd57ae8edd"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "pending_image_deletions",
        sa.Column("bucket", sa.String(), nullable=False),
        sa.Column("storage_key", sa.String(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("bucket", "storage_key"),
    )


def downgrade() -> None:
    op.drop_table("pending_image_deletions")