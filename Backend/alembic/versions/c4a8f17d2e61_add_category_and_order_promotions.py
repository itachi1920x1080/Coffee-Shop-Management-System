"""add category targets, promotion codes, and Buy X Get Y promotions

Revision ID: c4a8f17d2e61
Revises: 7d2b4e91c6af
Create Date: 2026-12-26 14:30:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "c4a8f17d2e61"
down_revision: Union[str, Sequence[str], None] = "7d2b4e91c6af"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _inspector():
    return sa.inspect(op.get_bind())


def _has_table(table_name: str) -> bool:
    return False if op.get_context().as_sql else _inspector().has_table(table_name)


def _has_column(table_name: str, column_name: str) -> bool:
    if op.get_context().as_sql:
        return False
    return any(column["name"] == column_name for column in _inspector().get_columns(table_name))


def _has_index(table_name: str, index_name: str) -> bool:
    if op.get_context().as_sql:
        return False
    return any(index["name"] == index_name for index in _inspector().get_indexes(table_name))


def _has_check(table_name: str, constraint_name: str) -> bool:
    if op.get_context().as_sql:
        return False
    return any(
        constraint["name"] == constraint_name
        for constraint in _inspector().get_check_constraints(table_name)
    )


def _has_unique(table_name: str, constraint_name: str) -> bool:
    if op.get_context().as_sql:
        return False
    return any(
        constraint["name"] == constraint_name
        for constraint in _inspector().get_unique_constraints(table_name)
    )


def _add_column_if_missing(table_name: str, column: sa.Column) -> None:
    if not _has_column(table_name, column.name):
        op.add_column(table_name, column)


def upgrade() -> None:
    discount_columns = (
        sa.Column("target_type", sa.String(length=20), nullable=False, server_default="all_products"),
        sa.Column("scope_type", sa.String(length=20), nullable=True),
        sa.Column("discount_code", sa.String(length=50), nullable=True),
        sa.Column("minimum_purchase", sa.Float(), nullable=True),
        sa.Column("maximum_discount", sa.Float(), nullable=True),
        sa.Column("buy_quantity", sa.Integer(), nullable=True),
        sa.Column("get_quantity", sa.Integer(), nullable=True),
    )
    for column in discount_columns:
        _add_column_if_missing("discounts", column)

    op.execute(
        sa.text(
            "UPDATE discounts SET target_type = 'products' "
            "WHERE discount_type IN ('individual', 'new_drink') AND target_type = 'all_products'"
        )
    )

    if not _has_table("discount_categories"):
        op.create_table(
            "discount_categories",
            sa.Column("discount_id", sa.Integer(), nullable=False),
            sa.Column("category_id", sa.Integer(), nullable=False),
            sa.ForeignKeyConstraint(["discount_id"], ["discounts.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["category_id"], ["categories.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("discount_id", "category_id"),
        )
    if not _has_table("discount_products"):
        op.create_table(
            "discount_products",
            sa.Column("discount_id", sa.Integer(), nullable=False),
            sa.Column("menu_id", sa.Integer(), nullable=False),
            sa.ForeignKeyConstraint(["discount_id"], ["discounts.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["menu_id"], ["menu.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("discount_id", "menu_id"),
        )
    op.execute(
        sa.text(
            """
            INSERT INTO discount_products (discount_id, menu_id)
            SELECT discounts.id, discounts.menu_id
            FROM discounts
            WHERE discounts.discount_type IN ('individual', 'new_drink')
              AND discounts.menu_id IS NOT NULL
              AND NOT EXISTS (
                SELECT 1 FROM discount_products
                WHERE discount_products.discount_id = discounts.id
                  AND discount_products.menu_id = discounts.menu_id
              )
            """
        )
    )

    target_scope_check = (
        "(target_type IN ('all_products', 'categories') AND scope_type IS NULL "
        "AND discount_type = 'all_menu' AND menu_id IS NULL) OR "
        "(target_type = 'products' AND scope_type IS NULL "
        "AND discount_type IN ('individual', 'new_drink')) OR "
        "(target_type IN ('seasonal', 'buy_x_get_y') "
        "AND scope_type IN ('all_products', 'categories', 'products') "
        "AND ((scope_type IN ('all_products', 'categories') "
        "AND discount_type = 'all_menu' AND menu_id IS NULL) OR "
        "(scope_type = 'products' AND discount_type IN ('individual', 'new_drink'))))"
    )
    check_constraints = (
        (
            "ck_discounts_target_type",
            "target_type IN ('all_products', 'categories', 'products', 'seasonal', 'buy_x_get_y')",
        ),
        ("ck_discounts_target_scope", target_scope_check),
        ("ck_discounts_minimum_purchase", "minimum_purchase IS NULL OR minimum_purchase >= 0"),
        ("ck_discounts_maximum_discount", "maximum_discount IS NULL OR maximum_discount > 0"),
        (
            "ck_discounts_buy_get_quantities",
            "(target_type = 'buy_x_get_y' AND buy_quantity > 0 AND get_quantity > 0) OR "
            "(target_type != 'buy_x_get_y' AND buy_quantity IS NULL AND get_quantity IS NULL)",
        ),
    )
    missing_checks = [
        (name, condition)
        for name, condition in check_constraints
        if not _has_check("discounts", name)
    ]
    remove_legacy_target_check = _has_check("discounts", "ck_discounts_menu_target")
    add_discount_code_unique = not _has_unique("discounts", "uq_discounts_discount_code")
    if op.get_bind().dialect.name == "sqlite":
        if remove_legacy_target_check or missing_checks or add_discount_code_unique:
            with op.batch_alter_table("discounts") as batch_op:
                if remove_legacy_target_check:
                    batch_op.drop_constraint("ck_discounts_menu_target", type_="check")
                for name, condition in missing_checks:
                    batch_op.create_check_constraint(name, condition)
                if add_discount_code_unique:
                    batch_op.create_unique_constraint(
                        "uq_discounts_discount_code",
                        ["discount_code"],
                    )
    else:
        if remove_legacy_target_check:
            op.drop_constraint("ck_discounts_menu_target", "discounts", type_="check")
        for name, condition in missing_checks:
            op.create_check_constraint(name, "discounts", condition)
        if add_discount_code_unique:
            op.create_unique_constraint("uq_discounts_discount_code", "discounts", ["discount_code"])
    if not _has_index("discounts", "ix_discounts_target_type"):
        op.create_index("ix_discounts_target_type", "discounts", ["target_type"], unique=False)

    history_columns = (
        sa.Column("target_type", sa.String(length=20), nullable=False, server_default="all_products"),
        sa.Column("scope_type", sa.String(length=20), nullable=True),
        sa.Column("discount_code", sa.String(length=50), nullable=True),
        sa.Column("category_names", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
        sa.Column("product_names", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
        sa.Column("minimum_purchase", sa.Float(), nullable=True),
        sa.Column("maximum_discount", sa.Float(), nullable=True),
        sa.Column("buy_quantity", sa.Integer(), nullable=True),
        sa.Column("get_quantity", sa.Integer(), nullable=True),
    )
    for column in history_columns:
        _add_column_if_missing("discount_history", column)
    op.execute(
        sa.text(
            "UPDATE discount_history SET target_type = 'products' "
            "WHERE discount_type IN ('individual', 'new_drink') AND target_type = 'all_products'"
        )
    )


def downgrade() -> None:
    raise RuntimeError(
        "Downgrading would remove promotion targeting and audit data. "
        "Preserve these records and handle rollback explicitly."
    )
