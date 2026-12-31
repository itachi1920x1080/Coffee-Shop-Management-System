"""add product poster table

Revision ID: bdaef56bc945
Revises: 99347df60445
Create Date: 2026-09-08 19:42:43.660280

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'bdaef56bc945'
down_revision: Union[str, Sequence[str], None] = '99347df60445'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    if not sa.inspect(op.get_bind()).has_table("product_posters"):
        op.create_table(
            "product_posters",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("menu_id", sa.Integer(), nullable=False),
            sa.Column("poster_path", sa.String(length=255), nullable=False),
            sa.Column("format", sa.String(length=50), nullable=True),
            sa.Column("prompt_used", sa.String(length=1000), nullable=True),
            sa.Column("created_by", sa.Integer(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
            sa.ForeignKeyConstraint(
                ["created_by"],
                ["users.id"],
            ),
            sa.ForeignKeyConstraint(
                ["menu_id"],
                ["menu.id"],
                ondelete="CASCADE",
            ),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_product_posters_id", "product_posters", ["id"], unique=False)


def downgrade() -> None:
    raise RuntimeError(
        "Downgrading would delete generated poster history. Back up or preserve those records first."
    )
