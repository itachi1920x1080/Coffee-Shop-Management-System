"""add recipe based stock control and availability settings

Revision ID: b764c2f2d901
Revises: c4a8f17d2e61
Create Date: 2026-12-26 15:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "b764c2f2d901"
down_revision: Union[str, Sequence[str], None] = "c4a8f17d2e61"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_table(table_name: str) -> bool:
    context = op.get_context()
    return False if context.as_sql else sa.inspect(op.get_bind()).has_table(table_name)


def upgrade() -> None:
    if not _has_table("menu_recipe_items"):
        op.create_table(
            "menu_recipe_items",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("menu_id", sa.Integer(), nullable=False),
            sa.Column("inventory_id", sa.Integer(), nullable=False),
            sa.Column("quantity_required", sa.Float(), nullable=False),
            sa.CheckConstraint("quantity_required > 0", name="ck_menu_recipe_quantity_positive"),
            sa.ForeignKeyConstraint(["inventory_id"], ["inventory.id"], ondelete="RESTRICT"),
            sa.ForeignKeyConstraint(["menu_id"], ["menu.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("menu_id", "inventory_id", name="uq_menu_recipe_menu_inventory"),
        )
        op.create_index("ix_menu_recipe_items_id", "menu_recipe_items", ["id"], unique=False)
        op.create_index("ix_menu_recipe_items_menu_id", "menu_recipe_items", ["menu_id"], unique=False)
        op.create_index("ix_menu_recipe_items_inventory_id", "menu_recipe_items", ["inventory_id"], unique=False)

    if not _has_table("order_inventory_deductions"):
        op.create_table(
            "order_inventory_deductions",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("order_id", sa.Integer(), nullable=False),
            sa.Column("inventory_id", sa.Integer(), nullable=False),
            sa.Column("quantity_deducted", sa.Float(), nullable=False),
            sa.Column("restored", sa.Boolean(), server_default=sa.false(), nullable=False),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("restored_at", sa.DateTime(), nullable=True),
            sa.CheckConstraint("quantity_deducted > 0", name="ck_order_inventory_deduction_positive"),
            sa.ForeignKeyConstraint(["inventory_id"], ["inventory.id"], ondelete="RESTRICT"),
            sa.ForeignKeyConstraint(["order_id"], ["orders.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("order_id", "inventory_id", name="uq_order_inventory_deduction"),
        )
        op.create_index("ix_order_inventory_deductions_id", "order_inventory_deductions", ["id"], unique=False)
        op.create_index("ix_order_inventory_deductions_order_id", "order_inventory_deductions", ["order_id"], unique=False)
        op.create_index("ix_order_inventory_deductions_inventory_id", "order_inventory_deductions", ["inventory_id"], unique=False)

    if not _has_table("system_settings"):
        op.create_table(
            "system_settings",
            sa.Column("key", sa.String(length=100), nullable=False),
            sa.Column("value", sa.String(length=255), nullable=False),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
            sa.PrimaryKeyConstraint("key"),
        )


def downgrade() -> None:
    raise RuntimeError("Downgrading stock control tables is blocked to preserve audit records.")
