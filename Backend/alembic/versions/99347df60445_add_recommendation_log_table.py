"""bootstrap the legacy business schema

Revision ID: 99347df60445
Revises: 
Create Date: 2026-09-08 18:07:39.407343

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '99347df60445'
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())
    created_tables = set()

    def create_table_if_missing(name: str, *columns, **constraints) -> None:
        if name not in existing_tables:
            op.create_table(name, *columns, **constraints)
            existing_tables.add(name)
            created_tables.add(name)

    create_table_if_missing(
        "categories",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(length=50), nullable=False),
        sa.Column("description", sa.String(length=255), nullable=True),
        sa.Column("icon", sa.String(length=10), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=True),
    )
    if "categories" in created_tables:
        op.create_index("ix_categories_id", "categories", ["id"], unique=False)
        op.create_index("ix_categories_name", "categories", ["name"], unique=True)

    create_table_if_missing(
        "customers",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("phone", sa.String(length=20), nullable=False),
        sa.Column("email", sa.String(length=100), nullable=True),
        sa.Column("is_regular", sa.Boolean(), nullable=True),
        sa.Column("visit_count", sa.Integer(), nullable=True),
    )
    if "customers" in created_tables:
        op.create_index("ix_customers_id", "customers", ["id"], unique=False)
        op.create_index("ix_customers_name", "customers", ["name"], unique=False)
        op.create_index("ix_customers_phone", "customers", ["phone"], unique=True)

    create_table_if_missing(
        "expenses",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("title", sa.String(length=100), nullable=False),
        sa.Column("amount", sa.Float(), nullable=False),
        sa.Column("category", sa.String(length=50), nullable=False),
        sa.Column("description", sa.String(length=255), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
    )
    if "expenses" in created_tables:
        op.create_index("ix_expenses_id", "expenses", ["id"], unique=False)

    create_table_if_missing(
        "inventory",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("item_name", sa.String(length=255), nullable=True),
        sa.Column("category", sa.String(length=255), nullable=True),
        sa.Column("quantity", sa.Float(), nullable=True),
        sa.Column("unit", sa.String(length=50), nullable=True),
        sa.Column("min_stock_level", sa.Float(), nullable=True),
        sa.Column("last_updated", sa.DateTime(), nullable=True),
    )
    if "inventory" in created_tables:
        op.create_index("ix_inventory_id", "inventory", ["id"], unique=False)
        op.create_index("ix_inventory_item_name", "inventory", ["item_name"], unique=False)
        op.create_index("ix_inventory_category", "inventory", ["category"], unique=False)

    create_table_if_missing(
        "rooms",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(length=255), nullable=True),
        sa.Column("capacity", sa.Integer(), nullable=True),
        sa.Column("price_per_hour", sa.Float(), nullable=True),
        sa.Column("status", sa.String(length=50), nullable=True),
    )
    if "rooms" in created_tables:
        op.create_index("ix_rooms_id", "rooms", ["id"], unique=False)
        op.create_index("ix_rooms_name", "rooms", ["name"], unique=False)

    create_table_if_missing(
        "tables",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("number", sa.String(length=20), nullable=False),
        sa.Column("capacity", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=True),
        sa.Column("floor", sa.String(length=50), nullable=True),
    )
    if "tables" in created_tables:
        op.create_index("ix_tables_id", "tables", ["id"], unique=False)
        op.create_index("ix_tables_number", "tables", ["number"], unique=True)

    create_table_if_missing(
        "users",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("username", sa.String(length=50), nullable=False),
        sa.Column("email", sa.String(length=100), nullable=False),
        sa.Column("hashed_password", sa.String(length=255), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=True),
        sa.Column("role", sa.String(length=20), nullable=True),
    )
    if "users" in created_tables:
        op.create_index("ix_users_id", "users", ["id"], unique=False)
        op.create_index("ix_users_email", "users", ["email"], unique=True)
        op.create_index("ix_users_username", "users", ["username"], unique=True)

    create_table_if_missing(
        "bookings",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("room_id", sa.Integer(), sa.ForeignKey("rooms.id"), nullable=True),
        sa.Column("customer_name", sa.String(length=255), nullable=True),
        sa.Column("customer_phone", sa.String(length=50), nullable=True),
        sa.Column("start_time", sa.DateTime(), nullable=True),
        sa.Column("end_time", sa.DateTime(), nullable=True),
        sa.Column("status", sa.String(length=50), nullable=True),
        sa.Column("payment_status", sa.String(length=50), nullable=True),
        sa.Column("payment_note", sa.String(length=255), nullable=True),
        sa.Column("total_price", sa.Float(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
    )
    if "bookings" in created_tables:
        op.create_index("ix_bookings_id", "bookings", ["id"], unique=False)

    create_table_if_missing(
        "inventory_logs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "inventory_id",
            sa.Integer(),
            sa.ForeignKey("inventory.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("action", sa.String(length=50), nullable=True),
        sa.Column("amount", sa.Float(), nullable=True),
        sa.Column("previous_quantity", sa.Float(), nullable=True),
        sa.Column("new_quantity", sa.Float(), nullable=True),
        sa.Column("performed_by", sa.String(length=255), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
    )
    if "inventory_logs" in created_tables:
        op.create_index("ix_inventory_logs_id", "inventory_logs", ["id"], unique=False)
        op.create_index(
            "ix_inventory_logs_inventory_id",
            "inventory_logs",
            ["inventory_id"],
            unique=False,
        )

    create_table_if_missing(
        "menu",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("code", sa.String(length=500), nullable=False, unique=True),
        sa.Column("category_id", sa.Integer(), sa.ForeignKey("categories.id"), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("price", sa.Float(), nullable=False),
        sa.Column("description", sa.String(length=255), nullable=True),
        sa.Column("image", sa.String(length=255), nullable=True),
        sa.Column("status", sa.Boolean(), nullable=True),
    )
    if "menu" in created_tables:
        op.create_index("ix_menu_id", "menu", ["id"], unique=False)

    create_table_if_missing(
        "orders",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("order_number", sa.String(length=50), nullable=False),
        sa.Column("table_id", sa.Integer(), sa.ForeignKey("tables.id"), nullable=True),
        sa.Column("customer_id", sa.Integer(), sa.ForeignKey("customers.id"), nullable=True),
        sa.Column("booking_id", sa.Integer(), sa.ForeignKey("bookings.id"), nullable=True),
        sa.Column("total_amount", sa.Float(), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.UniqueConstraint("order_number"),
    )
    if "orders" in created_tables:
        op.create_index("ix_orders_id", "orders", ["id"], unique=False)
        op.create_index("ix_orders_order_number", "orders", ["order_number"], unique=True)

    create_table_if_missing(
        "recommendation_logs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("customer_id", sa.Integer(), nullable=True),
        sa.Column("menu_id", sa.Integer(), sa.ForeignKey("menu.id"), nullable=True),
        sa.Column("action", sa.String(length=50), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=True),
    )
    if "recommendation_logs" in created_tables:
        op.create_index("ix_recommendation_logs_id", "recommendation_logs", ["id"], unique=False)

    create_table_if_missing(
        "order_items",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("order_id", sa.Integer(), sa.ForeignKey("orders.id"), nullable=False),
        sa.Column("menu_id", sa.Integer(), sa.ForeignKey("menu.id"), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("subtotal", sa.Float(), nullable=False),
    )
    if "order_items" in created_tables:
        op.create_index("ix_order_items_id", "order_items", ["id"], unique=False)

    create_table_if_missing(
        "payments",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("order_id", sa.Integer(), sa.ForeignKey("orders.id"), nullable=False, unique=True),
        sa.Column("exchange_rate", sa.Float(), nullable=False),
        sa.Column("amount_received", sa.Float(), nullable=False),
        sa.Column("payment_currency", sa.String(length=10), nullable=False),
        sa.Column("change_usd", sa.Float(), nullable=False),
        sa.Column("change_khr", sa.Float(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=True),
    )
    if "payments" in created_tables:
        op.create_index("ix_payments_id", "payments", ["id"], unique=False)


def downgrade() -> None:
    raise RuntimeError(
        "Downgrading the base schema would delete business data. Restore a backup instead."
    )
