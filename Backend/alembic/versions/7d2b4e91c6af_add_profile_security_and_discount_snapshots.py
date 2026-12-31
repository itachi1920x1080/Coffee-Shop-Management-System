"""add account profile, activity, token version, and discount snapshots

Revision ID: 7d2b4e91c6af
Revises: f75b1e0c8a5d
Create Date: 2026-12-26 13:30:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "7d2b4e91c6af"
down_revision: Union[str, Sequence[str], None] = "f75b1e0c8a5d"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_table(table_name: str) -> bool:
    context = op.get_context()
    return False if context.as_sql else sa.inspect(op.get_bind()).has_table(table_name)


def _has_column(table_name: str, column_name: str) -> bool:
    context = op.get_context()
    if context.as_sql:
        return False
    return any(
        column["name"] == column_name
        for column in sa.inspect(op.get_bind()).get_columns(table_name)
    )


def _has_index(table_name: str, index_name: str) -> bool:
    context = op.get_context()
    if context.as_sql:
        return False
    return any(
        index["name"] == index_name
        for index in sa.inspect(op.get_bind()).get_indexes(table_name)
    )


def upgrade() -> None:
    user_columns = (
        sa.Column("full_name", sa.String(length=100), nullable=True),
        sa.Column("phone", sa.String(length=30), nullable=True),
        sa.Column("profile_image", sa.String(length=255), nullable=True),
        sa.Column(
            "joined_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
        sa.Column("last_login", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "notification_preferences",
            sa.JSON(),
            server_default=sa.text("'{}'"),
            nullable=False,
        ),
        sa.Column("token_version", sa.Integer(), server_default="0", nullable=False),
    )
    for column in user_columns:
        if not _has_column("users", column.name):
            op.add_column("users", column)

    order_item_columns = (
        sa.Column("discount_type", sa.String(length=20), nullable=True),
        sa.Column("discount_value", sa.Float(), nullable=True),
        sa.Column("discount_unit", sa.String(length=12), nullable=True),
    )
    for column in order_item_columns:
        if not _has_column("order_items", column.name):
            op.add_column("order_items", column)

    if not _has_table("user_activities"):
        op.create_table(
            "user_activities",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("user_id", sa.Integer(), nullable=False),
            sa.Column("event", sa.String(length=50), nullable=False),
            sa.Column("details", sa.String(length=255), nullable=True),
            sa.Column(
                "created_at",
                sa.DateTime(timezone=True),
                server_default=sa.func.now(),
                nullable=False,
            ),
            sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
        )
    if not _has_index("user_activities", "ix_user_activities_user_created"):
        op.create_index(
            "ix_user_activities_user_created",
            "user_activities",
            ["user_id", "created_at"],
            unique=False,
        )
    if not _has_index("user_activities", "ix_user_activities_user_id"):
        op.create_index(
            "ix_user_activities_user_id",
            "user_activities",
            ["user_id"],
            unique=False,
        )
    if not _has_index("user_activities", "ix_user_activities_id"):
        op.create_index(
            "ix_user_activities_id",
            "user_activities",
            ["id"],
            unique=False,
        )

    if not _has_table("discount_history"):
        op.create_table(
            "discount_history",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("discount_id", sa.Integer(), nullable=True),
            sa.Column("menu_id", sa.Integer(), nullable=True),
            sa.Column("menu_name", sa.String(length=100), nullable=False),
            sa.Column("event", sa.String(length=30), nullable=False),
            sa.Column("name", sa.String(length=100), nullable=False),
            sa.Column("discount_type", sa.String(length=20), nullable=False),
            sa.Column("discount_value", sa.Float(), nullable=False),
            sa.Column("discount_unit", sa.String(length=12), nullable=False),
            sa.Column("start_date", sa.Date(), nullable=False),
            sa.Column("end_date", sa.Date(), nullable=False),
            sa.Column("is_active", sa.Boolean(), nullable=False),
            sa.Column("description", sa.String(length=255), nullable=True),
            sa.Column(
                "created_at",
                sa.DateTime(timezone=True),
                server_default=sa.func.now(),
                nullable=False,
            ),
            sa.ForeignKeyConstraint(
                ["discount_id"],
                ["discounts.id"],
                ondelete="SET NULL",
            ),
            sa.PrimaryKeyConstraint("id"),
        )
    for index_name, columns in (
        ("ix_discount_history_id", ["id"]),
        ("ix_discount_history_discount_id", ["discount_id"]),
        ("ix_discount_history_menu_id", ["menu_id"]),
        ("ix_discount_history_menu_created", ["menu_id", "created_at"]),
    ):
        if not _has_index("discount_history", index_name):
            op.create_index(index_name, "discount_history", columns, unique=False)


def downgrade() -> None:
    raise RuntimeError(
        "Downgrading would remove account settings and historical discount snapshots. "
        "Preserve these records and handle rollback explicitly."
    )
