from typing import List
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.db.database import get_db
from app.schemas.booking import RoomCreate, RoomUpdate, RoomResponse, BookingCreate, BookingUpdate, BookingResponse
from app.schemas.workspace import (
    FloorResponse,
    SofaAreaCreate,
    SofaAreaResponse,
    SofaAreaUpdate,
    WorkspaceOverview,
)
from app.crud import crud_booking
from app.crud import crud_workspace
from app.api.deps import get_current_manager, get_current_user
from app.models.booking import Room
from app.models.table import Table

router = APIRouter()


def _floor_number(floor_name, floors):
    if not floor_name:
        return None
    normalized = floor_name.strip().casefold()
    for floor in floors:
        if normalized == floor.name.strip().casefold():
            return floor.number
    if normalized == "ground floor":
        return next((floor.number for floor in floors if floor.number == 1), None)
    for floor in floors:
        if normalized in (f"floor {floor.number}", str(floor.number)):
            return floor.number
    return None


def _validate_floor(floor_name, floors):
    if _floor_number(floor_name, floors) is None:
        raise HTTPException(status_code=422, detail="Select a configured building floor")


@router.get("/building", response_model=WorkspaceOverview)
def read_building(db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    floors = crud_workspace.get_floors(db)
    rooms = (
        db.query(Room)
        .filter(Room.sync_status != "deleted")
        .order_by(Room.id)
        .all()
    )
    tables = (
        db.query(Table)
        .filter(Table.sync_status != "deleted")
        .order_by(Table.id)
        .all()
    )
    sofa_areas = crud_workspace.get_sofa_areas(db)

    return {
        "building": crud_workspace.get_building(db),
        "floors": floors,
        "rooms": [
            {
                "id": room.id,
                "name": room.name,
                "capacity": room.capacity,
                "price_per_hour": room.price_per_hour,
                "status": room.status,
                "floor": room.floor,
                "floor_number": _floor_number(room.floor, floors),
            }
            for room in rooms
        ],
        "tables": [
            {
                "id": table.id,
                "number": table.number,
                "capacity": table.capacity,
                "status": table.status,
                "floor": table.floor,
                "floor_number": _floor_number(table.floor, floors),
            }
            for table in tables
        ],
        "sofa_areas": [
            {
                "id": sofa.id,
                "name": sofa.name,
                "floor": sofa.floor,
                "capacity": sofa.capacity,
                "status": sofa.status,
                "floor_number": _floor_number(sofa.floor, floors),
            }
            for sofa in sofa_areas
        ],
    }


@router.get("/floors", response_model=list[FloorResponse])
def read_floors(db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    return crud_workspace.get_floors(db)


@router.get("/sofas", response_model=list[SofaAreaResponse])
def read_sofa_areas(db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    floors = crud_workspace.get_floors(db)
    return [
        {
            "id": sofa.id,
            "name": sofa.name,
            "floor": sofa.floor,
            "capacity": sofa.capacity,
            "status": sofa.status,
            "floor_number": _floor_number(sofa.floor, floors),
        }
        for sofa in crud_workspace.get_sofa_areas(db)
    ]


@router.post("/sofas", response_model=SofaAreaResponse, status_code=status.HTTP_201_CREATED)
def create_sofa_area(
    sofa_area: SofaAreaCreate,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_manager),
):
    _validate_floor(sofa_area.floor, crud_workspace.get_floors(db))
    if crud_workspace.get_sofa_area_by_name(db, sofa_area.name):
        raise HTTPException(status_code=400, detail="Sofa area name already exists")
    return crud_workspace.create_sofa_area(db, sofa_area)


@router.put("/sofas/{sofa_area_id}", response_model=SofaAreaResponse)
def update_sofa_area(
    sofa_area_id: int,
    sofa_area_in: SofaAreaUpdate,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_manager),
):
    db_sofa_area = crud_workspace.get_sofa_area(db, sofa_area_id)
    if not db_sofa_area:
        raise HTTPException(status_code=404, detail="Sofa area not found")
    if sofa_area_in.floor is not None:
        _validate_floor(sofa_area_in.floor, crud_workspace.get_floors(db))
    if sofa_area_in.name:
        existing = crud_workspace.get_sofa_area_by_name(db, sofa_area_in.name)
        if existing and existing.id != sofa_area_id:
            raise HTTPException(status_code=400, detail="Sofa area name already exists")
    updated = crud_workspace.update_sofa_area(db, db_sofa_area, sofa_area_in)
    return {
        "id": updated.id,
        "name": updated.name,
        "floor": updated.floor,
        "capacity": updated.capacity,
        "status": updated.status,
        "floor_number": _floor_number(updated.floor, crud_workspace.get_floors(db)),
    }


@router.delete("/sofas/{sofa_area_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_sofa_area(
    sofa_area_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_manager),
):
    db_sofa_area = crud_workspace.get_sofa_area(db, sofa_area_id)
    if not db_sofa_area:
        raise HTTPException(status_code=404, detail="Sofa area not found")
    crud_workspace.delete_sofa_area(db, db_sofa_area)
    return None


# --- Room Endpoints ---
@router.get("/rooms", response_model=List[RoomResponse])
def read_rooms(skip: int = 0, limit: int = 100, db: Session = Depends(get_db), current_user = Depends(get_current_user)):
    return crud_booking.get_rooms(db, skip=skip, limit=limit)

@router.post("/rooms", response_model=RoomResponse)
def create_room(room: RoomCreate, db: Session = Depends(get_db), current_user = Depends(get_current_manager)):
    _validate_floor(room.floor, crud_workspace.get_floors(db))
    if crud_booking.get_room_by_name(db, room.name):
        raise HTTPException(status_code=400, detail="Room name already exists")
    return crud_booking.create_room(db=db, room=room)

@router.put("/rooms/{room_id}", response_model=RoomResponse)
def update_room(room_id: int, room_in: RoomUpdate, db: Session = Depends(get_db), current_user = Depends(get_current_manager)):
    db_room = crud_booking.get_room(db, room_id=room_id)
    if not db_room:
        raise HTTPException(status_code=404, detail="Room not found")
    if room_in.floor is not None:
        _validate_floor(room_in.floor, crud_workspace.get_floors(db))
    if room_in.name:
        existing_room = crud_booking.get_room_by_name(db, room_in.name)
        if existing_room and existing_room.id != room_id:
            raise HTTPException(status_code=400, detail="Room name already exists")
    return crud_booking.update_room(db=db, db_room=db_room, room_in=room_in)

@router.delete("/rooms/{room_id}")
def delete_room(room_id: int, db: Session = Depends(get_db), current_user = Depends(get_current_manager)):
    db_room = crud_booking.get_room(db, room_id=room_id)
    if not db_room:
        raise HTTPException(status_code=404, detail="Room not found")
    if db_room.bookings:
        raise HTTPException(status_code=409, detail="Room has booking history and cannot be deleted")
    crud_booking.delete_room(db=db, db_room=db_room)
    return {"message": "Room deleted successfully"}


# --- Booking Endpoints ---
@router.get("/bookings", response_model=List[BookingResponse])
def read_bookings(skip: int = 0, limit: int = 100, db: Session = Depends(get_db), current_user = Depends(get_current_user)):
    return crud_booking.get_bookings(db, skip=skip, limit=limit)

@router.post("/bookings", response_model=BookingResponse)
def create_booking(booking: BookingCreate, db: Session = Depends(get_db), current_user = Depends(get_current_user)):
    # Check if room exists
    db_room = crud_booking.get_room(db, room_id=booking.room_id)
    if not db_room:
        raise HTTPException(status_code=404, detail="Room not found")
    if db_room.sync_status == "deleted":
        raise HTTPException(status_code=409, detail="Room is unavailable.")
    return crud_booking.create_booking(db=db, booking=booking)

@router.put("/bookings/{booking_id}", response_model=BookingResponse)
def update_booking(booking_id: int, booking_in: BookingUpdate, db: Session = Depends(get_db), current_user = Depends(get_current_user)):
    db_booking = crud_booking.get_booking(db, booking_id=booking_id)
    if not db_booking:
        raise HTTPException(status_code=404, detail="Booking not found")
    
    # Check if new room exists
    if booking_in.room_id is not None:
        db_room = crud_booking.get_room(db, room_id=booking_in.room_id)
        if not db_room:
            raise HTTPException(status_code=404, detail="New Room not found")
        if db_room.sync_status == "deleted":
            raise HTTPException(status_code=409, detail="Room is unavailable.")

    return crud_booking.update_booking(db=db, db_booking=db_booking, booking_in=booking_in)

@router.delete("/bookings/{booking_id}")
def delete_booking(booking_id: int, db: Session = Depends(get_db), current_user = Depends(get_current_user)):
    db_booking = crud_booking.get_booking(db, booking_id=booking_id)
    if not db_booking:
        raise HTTPException(status_code=404, detail="Booking not found")
    crud_booking.delete_booking(db=db, db_booking=db_booking)
    return {"message": "Booking deleted successfully"}
