"""add discount management and order item discount snapshots

Revision ID: e4d8c3a1b702
Revises: c71e960edc1a
Create Date: 2026-12-26 11:40:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "e4d8c3a1b702"
down_revision: Union[str, Sequence[str], None] = "c71e960edc1a"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_table(table_name: str) -> bool:
    return sa.inspect(op.get_bind()).has_table(table_name)


def _has_column(table_name: str, column_name: str) -> bool:
    return any(
        column["name"] == column_name
        for column in sa.inspect(op.get_bind()).get_columns(table_name)
    )


def _has_index(table_name: str, index_name: str) -> bool:
    return any(
        index["name"] == index_name
        for index in sa.inspect(op.get_bind()).get_indexes(table_name)
    )


def upgrade() -> None:
    if not _has_table("discounts"):
        op.create_table(
            "discounts",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("name", sa.String(length=100), nullable=False),
            sa.Column("discount_type", sa.String(length=20), nullable=False),
            sa.Column("menu_id", sa.Integer(), nullable=True),
            sa.Column("discount_value", sa.Float(), nullable=False),
            sa.Column("discount_unit", sa.String(length=12), nullable=False),
            sa.Column("start_date", sa.Date(), nullable=False),
            sa.Column("end_date", sa.Date(), nullable=False),
            sa.Column("is_active", sa.Boolean(), server_default=sa.true(), nullable=False),
            sa.Column("description", sa.String(length=255), nullable=True),
            sa.Column(
                "created_at",
                sa.DateTime(timezone=True),
                server_default=sa.func.now(),
                nullable=False,
            ),
            sa.CheckConstraint(
                "discount_value > 0",
                name="ck_discounts_value_positive",
            ),
            sa.CheckConstraint(
                "discount_unit IN ('percentage', 'fixed')",
                name="ck_discounts_unit",
            ),
            sa.CheckConstraint(
                "discount_type IN ('all_menu', 'individual', 'new_drink')",
                name="ck_discounts_type",
            ),
            sa.CheckConstraint(
                "(discount_type = 'all_menu' AND menu_id IS NULL) OR "
                "(discount_type IN ('individual', 'new_drink') AND menu_id IS NOT NULL)",
                name="ck_discounts_menu_target",
            ),
            sa.CheckConstraint(
                "discount_unit != 'percentage' OR discount_value <= 100",
                name="ck_discounts_percentage_max",
            ),
            sa.ForeignKeyConstraint(
                ["menu_id"],
                ["menu.id"],
                ondelete="CASCADE",
            ),
            sa.PrimaryKeyConstraint("id"),
        )
    for index_name, columns in (
        ("ix_discounts_id", ["id"]),
        ("ix_discounts_menu_id", ["menu_id"]),
        ("ix_discounts_active_dates", ["is_active", "start_date", "end_date"]),
    ):
        if not _has_index("discounts", index_name):
            op.create_index(index_name, "discounts", columns, unique=False)
    if not _has_column("order_items", "discount_amount"):
        op.add_column(
            "order_items",
            sa.Column(
                "discount_amount",
                sa.Float(),
                server_default=sa.text("0"),
                nullable=False,
            ),
        )
    if not _has_column("order_items", "discount_name"):
        op.add_column(
            "order_items",
            sa.Column("discount_name", sa.String(length=100), nullable=True),
        )


def downgrade() -> None:
    op.drop_column("order_items", "discount_name")
    op.drop_column("order_items", "discount_amount")
    op.drop_index("ix_discounts_active_dates", table_name="discounts")
    op.drop_index("ix_discounts_menu_id", table_name="discounts")
    op.drop_index("ix_discounts_id", table_name="discounts")
    op.drop_table("discounts")
