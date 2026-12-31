"""add persisted building and seating workspace data

Revision ID: f75b1e0c8a5d
Revises: e4d8c3a1b702
Create Date: 2026-12-26 12:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "f75b1e0c8a5d"
down_revision: Union[str, Sequence[str], None] = "e4d8c3a1b702"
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
    if not _has_table("buildings"):
        op.create_table(
            "buildings",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("name", sa.String(length=100), nullable=False),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("name"),
        )
    if not _has_index("buildings", "ix_buildings_id"):
        op.create_index("ix_buildings_id", "buildings", ["id"], unique=False)

    if not _has_table("floors"):
        op.create_table(
            "floors",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("building_id", sa.Integer(), nullable=False),
            sa.Column("number", sa.Integer(), nullable=False),
            sa.Column("name", sa.String(length=100), nullable=False),
            sa.ForeignKeyConstraint(["building_id"], ["buildings.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("building_id", "number", name="uq_floors_building_number"),
        )
    if not _has_index("floors", "ix_floors_id"):
        op.create_index("ix_floors_id", "floors", ["id"], unique=False)

    if not op.get_context().as_sql and not _has_table("rooms"):
        raise RuntimeError("The rooms table must exist before applying the workspace migration.")
    if not _has_column("rooms", "floor"):
        op.add_column("rooms", sa.Column("floor", sa.String(length=50), nullable=True))
    if not _has_table("sofa_areas"):
        op.create_table(
            "sofa_areas",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("name", sa.String(length=100), nullable=False),
            sa.Column(
                "floor",
                sa.String(length=50),
                server_default="Ground Floor",
                nullable=False,
            ),
            sa.Column("capacity", sa.Integer(), server_default="4", nullable=False),
            sa.Column("status", sa.String(length=20), server_default="Available", nullable=False),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("name"),
        )
    if not _has_index("sofa_areas", "ix_sofa_areas_id"):
        op.create_index("ix_sofa_areas_id", "sofa_areas", ["id"], unique=False)

    op.execute(
        """
        INSERT INTO buildings (name)
        SELECT 'Coffee Shop'
        WHERE NOT EXISTS (SELECT 1 FROM buildings WHERE name = 'Coffee Shop')
        """
    )
    for number, name in (
        (1, "Ground Floor"),
        (2, "Floor 2"),
        (3, "Floor 3"),
        (4, "Floor 4"),
        (5, "Floor 5"),
    ):
        op.execute(
            sa.text(
                """
                INSERT INTO floors (building_id, number, name)
                SELECT buildings.id, :number, :name
                FROM buildings
                WHERE buildings.name = 'Coffee Shop'
                  AND NOT EXISTS (
                    SELECT 1 FROM floors
                    WHERE floors.building_id = buildings.id AND floors.number = :number
                  )
                """
            ).bindparams(number=number, name=name)
        )

    for number in range(1, 11):
        floor_number = ((number - 1) // 2) + 1
        floor_name = "Ground Floor" if floor_number == 1 else f"Floor {floor_number}"
        room_name = f"Room {number:02d}"
        op.execute(
            sa.text(
                """
                INSERT INTO rooms (name, capacity, price_per_hour, status, floor)
                SELECT :name, 1, 0, 'Available', :floor
                WHERE NOT EXISTS (
                    SELECT 1 FROM rooms WHERE LOWER(name) = LOWER(:name)
                )
                """
            ).bindparams(name=room_name, floor=floor_name)
        )

    for number in range(1, 11):
        op.execute(
            sa.text(
                """
                INSERT INTO tables (number, capacity, status, floor)
                SELECT :number, 4, 'Available', 'Ground Floor'
                WHERE NOT EXISTS (
                    SELECT 1 FROM tables WHERE LOWER(number) = LOWER(:number)
                )
                """
            ).bindparams(number=f"Table {number:02d}")
        )

    for number in range(1, 5):
        op.execute(
            sa.text(
                """
                INSERT INTO sofa_areas (name, floor, capacity, status)
                SELECT :name, 'Ground Floor', 4, 'Available'
                WHERE NOT EXISTS (
                    SELECT 1 FROM sofa_areas WHERE LOWER(name) = LOWER(:name)
                )
                """
            ).bindparams(name=f"Sofa {number:02d}")
        )


def downgrade() -> None:
    raise RuntimeError(
        "Downgrading would delete workspace records. Back up and migrate these records "
        "explicitly before removing the workspace schema."
    )
