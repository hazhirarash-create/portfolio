"""add s3 image metadata

Revision ID: e7fd57ae8edd
Revises: 627a31e10de3
Create Date: 2026-11-20 19:17:52.100537

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "e7fd57ae8edd"
down_revision: Union[str, Sequence[str], None] = "627a31e10de3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Some older databases have a nullable column despite the previous revision.
    context = op.get_context()
    if context.as_sql or any(
        column["name"] == "is_published" and column["nullable"]
        for column in sa.inspect(op.get_bind()).get_columns("projects")
    ):
        with op.batch_alter_table("projects") as batch_op:
            batch_op.alter_column(
                "is_published",
                existing_type=sa.Boolean(),
                nullable=False,
            )

    with op.batch_alter_table("images") as batch_op:
        batch_op.add_column(
            sa.Column("storage_key", sa.String(), nullable=True)
        )
        batch_op.add_column(
            sa.Column("content_type", sa.String(), nullable=True)
        )
        batch_op.add_column(
            sa.Column("size_bytes", sa.Integer(), nullable=True)
        )
        batch_op.create_unique_constraint(
            "uq_images_storage_key",
            ["storage_key"],
        )


def downgrade() -> None:
    with op.batch_alter_table("images") as batch_op:
        batch_op.drop_constraint(
            "uq_images_storage_key",
            type_="unique",
        )
        batch_op.drop_column("size_bytes")
        batch_op.drop_column("content_type")
        batch_op.drop_column("storage_key")
