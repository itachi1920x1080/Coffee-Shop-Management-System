"""add Action Color promotion fields to orders

Revision ID: c71e960edc1a
Revises: a8c45eb0bd1e
Create Date: 2026-09-10 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "c71e960edc1a"
down_revision: Union[str, Sequence[str], None] = "a8c45eb0bd1e"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_column(table_name: str, column_name: str) -> bool:
    return any(
        column["name"] == column_name
        for column in sa.inspect(op.get_bind()).get_columns(table_name)
    )


def upgrade() -> None:
    if not _has_column("orders", "subtotal_amount"):
        op.add_column(
            "orders",
            sa.Column("subtotal_amount", sa.Float(), server_default=sa.text("0"), nullable=False),
        )
        op.execute(sa.text("UPDATE orders SET subtotal_amount = total_amount"))
    if not _has_column("orders", "discount_amount"):
        op.add_column(
            "orders",
            sa.Column("discount_amount", sa.Float(), server_default=sa.text("0"), nullable=False),
        )
    if not _has_column("orders", "promotion_code"):
        op.add_column("orders", sa.Column("promotion_code", sa.String(length=50), nullable=True))


def downgrade() -> None:
    op.drop_column("orders", "promotion_code")
    op.drop_column("orders", "discount_amount")
    op.drop_column("orders", "subtotal_amount")
