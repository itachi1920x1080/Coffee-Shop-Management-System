"""add offline sync metadata columns to core tables

Revision ID: d91a3c7e4b20
Revises: b764c2f2d901
Create Date: 2026-12-26 16:00:00.000000
"""
from typing import Sequence, Union
import uuid

from alembic import op
import sqlalchemy as sa


revision: str = "d91a3c7e4b20"
down_revision: Union[str, Sequence[str], None] = "b764c2f2d901"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

FULL_SYNC_TABLES = (
    "users",
    "categories",
    "menu",
    "menu_recipe_items",
    "inventory",
    "customers",
    "tables",
    "rooms",
    "bookings",
    "buildings",
    "floors",
    "sofa_areas",
    "discounts",
    "orders",
    "expenses",
)

LIGHT_SYNC_TABLES = (
    "inventory_logs",
    "order_items",
    "order_inventory_deductions",
    "payments",
)


def _has_column(table_name: str, column_name: str) -> bool:
    context = op.get_context()
    if context.as_sql:
        return False
    return any(
        column["name"] == column_name
        for column in sa.inspect(op.get_bind()).get_columns(table_name)
    )


def _has_table(table_name: str) -> bool:
    context = op.get_context()
    return False if context.as_sql else sa.inspect(op.get_bind()).has_table(table_name)


def _has_index(table_name: str, index_name: str) -> bool:
    context = op.get_context()
    if context.as_sql:
        return False
    return any(
        index["name"] == index_name
        for index in sa.inspect(op.get_bind()).get_indexes(table_name)
    )


def _backfill_uuid(table_name: str) -> None:
    bind = op.get_bind()
    rows = bind.execute(sa.text(f"SELECT id FROM {table_name} WHERE uuid IS NULL")).fetchall()
    for (row_id,) in rows:
        bind.execute(
            sa.text(f"UPDATE {table_name} SET uuid = :u WHERE id = :id"),
            {"u": str(uuid.uuid4()), "id": row_id},
        )


def upgrade() -> None:
    is_sqlite = op.get_bind().dialect.name == "sqlite"
    for table_name in FULL_SYNC_TABLES + LIGHT_SYNC_TABLES:
        if not _has_column(table_name, "uuid"):
            op.add_column(table_name, sa.Column("uuid", sa.String(length=36), nullable=True))
            _backfill_uuid(table_name)
        idx_name = f"ix_{table_name}_uuid"
        if not _has_index(table_name, idx_name):
            op.create_index(idx_name, table_name, ["uuid"], unique=True)
        if not _has_column(table_name, "sync_status"):
            op.add_column(
                table_name,
                sa.Column("sync_status", sa.String(length=20), server_default="synced", nullable=False),
            )
        if not _has_column(table_name, "last_synced_at"):
            op.add_column(
                table_name,
                sa.Column("last_synced_at", sa.DateTime(timezone=True), nullable=True),
            )

    for table_name in FULL_SYNC_TABLES + ("order_items", "order_inventory_deductions", "payments"):
        if not _has_column(table_name, "updated_at"):
            op.add_column(
                table_name,
                sa.Column(
                    "updated_at",
                    sa.DateTime(timezone=True),
                    server_default=None if is_sqlite else sa.func.now(),
                    nullable=True,
                ),
            )

    for table_name in FULL_SYNC_TABLES + ("system_settings",):
        if table_name == "system_settings":
            if not _has_column("system_settings", "sync_status"):
                op.add_column(
                    "system_settings",
                    sa.Column("sync_status", sa.String(length=20), server_default="synced", nullable=False),
                )
            if not _has_column("system_settings", "last_synced_at"):
                op.add_column(
                    "system_settings",
                    sa.Column("last_synced_at", sa.DateTime(timezone=True), nullable=True),
                )
        if not _has_column(table_name, "last_synced_hash"):
            op.add_column(table_name, sa.Column("last_synced_hash", sa.String(length=64), nullable=True))

    if not _has_table("sync_outbox"):
        op.create_table(
            "sync_outbox",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("uuid", sa.String(length=36), nullable=False),
            sa.Column("record_uuid", sa.String(length=36), nullable=False),
            sa.Column("entity_type", sa.String(length=50), nullable=False),
            sa.Column("local_id", sa.String(length=64), nullable=True),
            sa.Column("operation", sa.String(length=30), nullable=False),
            sa.Column("payload", sa.JSON(), nullable=False),
            sa.Column("status", sa.String(length=20), nullable=False),
            sa.Column("retry_count", sa.Integer(), nullable=False),
            sa.Column("last_error", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("synced_at", sa.DateTime(timezone=True), nullable=True),
            sa.PrimaryKeyConstraint("id"),
        )
    for index_name, column_name, unique in (
        ("ix_sync_outbox_id", "id", False),
        ("ix_sync_outbox_uuid", "uuid", True),
        ("ix_sync_outbox_record_uuid", "record_uuid", False),
        ("ix_sync_outbox_entity_type", "entity_type", False),
        ("ix_sync_outbox_status", "status", False),
    ):
        if not _has_index("sync_outbox", index_name):
            op.create_index(index_name, "sync_outbox", [column_name], unique=unique)

    if not _has_table("sync_conflicts"):
        op.create_table(
            "sync_conflicts",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("uuid", sa.String(length=36), nullable=False),
            sa.Column("entity_type", sa.String(length=50), nullable=False),
            sa.Column("entity_uuid", sa.String(length=36), nullable=False),
            sa.Column("local_id", sa.String(length=64), nullable=True),
            sa.Column("remote_id", sa.String(length=64), nullable=True),
            sa.Column("display_name", sa.String(length=255), nullable=False),
            sa.Column("local_data", sa.JSON(), nullable=False),
            sa.Column("remote_data", sa.JSON(), nullable=False),
            sa.Column("local_updated_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("remote_updated_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("status", sa.String(length=30), nullable=False),
            sa.Column("resolution_note", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
            sa.PrimaryKeyConstraint("id"),
        )
    for index_name, column_name, unique in (
        ("ix_sync_conflicts_id", "id", False),
        ("ix_sync_conflicts_uuid", "uuid", True),
        ("ix_sync_conflicts_entity_type", "entity_type", False),
        ("ix_sync_conflicts_entity_uuid", "entity_uuid", False),
    ):
        if not _has_index("sync_conflicts", index_name):
            op.create_index(index_name, "sync_conflicts", [column_name], unique=unique)

    if not _has_table("sync_state"):
        op.create_table(
            "sync_state",
            sa.Column("key", sa.String(length=64), nullable=False),
            sa.Column("status", sa.String(length=20), nullable=False),
            sa.Column("is_online", sa.Integer(), nullable=False),
            sa.Column("last_successful_sync_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("last_attempt_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("last_error", sa.Text(), nullable=True),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.PrimaryKeyConstraint("key"),
        )


def downgrade() -> None:
    raise RuntimeError("Downgrading sync metadata would break offline synchronization integrity.")
