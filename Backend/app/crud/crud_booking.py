from datetime import datetime, timezone

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.booking import Booking, Room
from app.schemas.booking import BookingCreate, BookingUpdate, RoomCreate, RoomUpdate
from app.services.sync_service import queue_sync_change, trigger_background_sync_if_local


# --- Room CRUD ---
def get_rooms(db: Session, skip: int = 0, limit: int = 100):
    return (
        db.query(Room)
        .filter(Room.sync_status != "deleted")
        .offset(skip)
        .limit(limit)
        .all()
    )


def get_room(db: Session, room_id: int):
    return db.query(Room).filter(Room.id == room_id).first()


def get_room_by_name(db: Session, name: str):
    return db.query(Room).filter(func.lower(Room.name) == name.strip().lower()).first()


def create_room(db: Session, room: RoomCreate):
    room_data = room.model_dump()
    room_data["name"] = room_data["name"].strip()
    db_room = Room(**room_data)
    db.add(db_room)
    db.flush()
    queue_sync_change(db, "room", db_room, operation="upsert")
    db.commit()
    db.refresh(db_room)
    trigger_background_sync_if_local(db)
    return db_room


def update_room(db: Session, db_room: Room, room_in: RoomUpdate):
    update_data = room_in.model_dump(exclude_unset=True)
    if update_data.get("name") is not None:
        update_data["name"] = update_data["name"].strip()
    for key, value in update_data.items():
        setattr(db_room, key, value)
    db_room.updated_at = datetime.now(timezone.utc)
    db.add(db_room)
    db.flush()
    queue_sync_change(db, "room", db_room, operation="upsert")
    db.commit()
    db.refresh(db_room)
    trigger_background_sync_if_local(db)
    return db_room


def delete_room(db: Session, db_room: Room):
    queue_sync_change(db, "room", db_room, operation="delete")
    db.delete(db_room)
    db.commit()
    trigger_background_sync_if_local(db)
    return db_room


# --- Booking CRUD ---
def get_bookings(db: Session, skip: int = 0, limit: int = 100):
    return db.query(Booking).order_by(Booking.start_time.desc()).offset(skip).limit(limit).all()


def get_booking(db: Session, booking_id: int):
    return db.query(Booking).filter(Booking.id == booking_id).first()


def create_booking(db: Session, booking: BookingCreate):
    db_booking = Booking(**booking.model_dump())
    db.add(db_booking)
    db.flush()
    queue_sync_change(db, "booking", db_booking, operation="upsert")
    db.commit()
    db.refresh(db_booking)
    trigger_background_sync_if_local(db)
    return db_booking


def update_booking(db: Session, db_booking: Booking, booking_in: BookingUpdate):
    update_data = booking_in.model_dump(exclude_unset=True)
    for key, value in update_data.items():
        setattr(db_booking, key, value)
    db_booking.updated_at = datetime.now(timezone.utc)
    db.add(db_booking)
    db.flush()
    queue_sync_change(db, "booking", db_booking, operation="upsert")
    db.commit()
    db.refresh(db_booking)
    trigger_background_sync_if_local(db)
    return db_booking


def delete_booking(db: Session, db_booking: Booking):
    queue_sync_change(db, "booking", db_booking, operation="delete")
    db.delete(db_booking)
    db.commit()
    trigger_background_sync_if_local(db)
    return db_booking
