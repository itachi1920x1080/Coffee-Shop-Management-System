"""add durable cloud sync deletion tombstones

Revision ID: e6f4a2c91b73
Revises: d91a3c7e4b20
Create Date: 2026-12-31 00:00:00.000000
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "e6f4a2c91b73"
down_revision: Union[str, Sequence[str], None] = "d91a3c7e4b20"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    if not sa.inspect(op.get_bind()).has_table("sync_tombstones"):
        op.create_table(
            "sync_tombstones",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("event_uuid", sa.String(length=36), nullable=False),
            sa.Column("entity_type", sa.String(length=50), nullable=False),
            sa.Column("record_uuid", sa.String(length=36), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("event_uuid"),
        )
    index_names = {
        index["name"] for index in sa.inspect(op.get_bind()).get_indexes("sync_tombstones")
    }
    for index_name, column_name in (
        ("ix_sync_tombstones_event_uuid", "event_uuid"),
        ("ix_sync_tombstones_entity_type", "entity_type"),
        ("ix_sync_tombstones_record_uuid", "record_uuid"),
    ):
        if index_name not in index_names:
            op.create_index(index_name, "sync_tombstones", [column_name], unique=False)


def downgrade() -> None:
    raise RuntimeError("Downgrading sync tombstones would discard cloud deletion history.")
