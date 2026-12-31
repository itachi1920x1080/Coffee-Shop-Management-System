from datetime import datetime
import importlib.util
from pathlib import Path

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from alembic.operations import Operations
from alembic.runtime.migration import MigrationContext
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.api.routes import booking as workspace_routes
from app.db.database import Base
from app.models import booking, category, customer, discount, expense, inventory, menu, order, payment, poster, recommendation_log, table, user, workspace
from app.schemas.workspace import SofaAreaUpdate


@pytest.fixture
def db_session():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        yield session
    Base.metadata.drop_all(engine)
    engine.dispose()


def test_building_overview_returns_database_floors_and_workspace_statuses(db_session):
    building = workspace.Building(name="Coffee Shop")
    db_session.add(building)
    db_session.flush()
    db_session.add_all(
        workspace.Floor(
            building_id=building.id,
            number=number,
            name="Ground Floor" if number == 1 else f"Floor {number}",
        )
        for number in range(1, 6)
    )
    db_session.add_all(
        [
            booking.Room(name="Meeting Room", capacity=8, price_per_hour=12, status="Available", floor="Floor 2"),
            table.Table(number="Table 01", capacity=4, status="Reserved", floor="Ground Floor"),
            workspace.SofaArea(name="Sofa 01", capacity=4, status="Occupied", floor="Floor 3"),
        ]
    )
    db_session.commit()

    result = workspace_routes.read_building(db=db_session, current_user=object())

    assert result["building"].name == "Coffee Shop"
    assert [floor.number for floor in result["floors"]] == [1, 2, 3, 4, 5]
    assert result["rooms"][0]["floor_number"] == 2
    assert result["tables"][0]["floor_number"] == 1
    assert result["tables"][0]["status"] == "Reserved"
    assert result["sofa_areas"][0]["floor_number"] == 3
    assert result["sofa_areas"][0]["status"] == "Occupied"


def test_sofa_status_updates_are_persisted(db_session):
    sofa = workspace.SofaArea(name="Sofa 01", capacity=4, status="Available", floor="Ground Floor")
    db_session.add(sofa)
    db_session.commit()

    result = workspace_routes.update_sofa_area(
        sofa_area_id=sofa.id,
        sofa_area_in=SofaAreaUpdate(status="Maintenance"),
        db=db_session,
        current_user=object(),
    )

    assert result["status"] == "Maintenance"
    assert workspace_routes.crud_workspace.get_sofa_area(db_session, sofa.id).status == "Maintenance"


def test_room_with_booking_history_cannot_be_deleted(db_session):
    room = booking.Room(name="Booked Room", capacity=4, price_per_hour=10, status="Occupied")
    db_session.add(room)
    db_session.flush()
    db_session.add(
        booking.Booking(
            room_id=room.id,
            customer_name="Existing Customer",
            start_time=datetime(2026, 12, 26, 10),
            end_time=datetime(2026, 12, 26, 11),
        )
    )
    db_session.commit()

    with pytest.raises(HTTPException) as error:
        workspace_routes.delete_room(room.id, db_session, object())

    assert error.value.status_code == 409
    assert db_session.get(booking.Room, room.id) is not None


def test_workspace_migration_seeds_layout_idempotently(db_session):
    migration_path = (
        Path(__file__).parents[1]
        / "alembic"
        / "versions"
        / "f75b1e0c8a5d_add_interactive_workspace.py"
    )
    spec = importlib.util.spec_from_file_location("workspace_migration", migration_path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)

    context = MigrationContext.configure(db_session.connection())
    with Operations.context(context):
        migration.upgrade()
        migration.upgrade()

    assert db_session.query(workspace.Building).count() == 1
    assert db_session.query(workspace.Floor).count() == 5
    assert db_session.query(booking.Room).count() == 10
    assert db_session.query(table.Table).count() == 10
    assert db_session.query(workspace.SofaArea).count() == 4
