import datetime

from sqlalchemy import Column, DateTime, Float, ForeignKey, Integer, String
from sqlalchemy.orm import relationship

from app.db.database import Base
from app.models.sync_mixin import SyncMetadataMixin


class Room(SyncMetadataMixin, Base):
    __tablename__ = "rooms"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(255), index=True)
    capacity = Column(Integer, default=1)
    price_per_hour = Column(Float, default=0.0)
    status = Column(String(50), default="Available")  # Available, Occupied, Maintenance
    floor = Column(String(50), nullable=True)

    bookings = relationship("Booking", back_populates="room")


class Booking(SyncMetadataMixin, Base):
    __tablename__ = "bookings"

    id = Column(Integer, primary_key=True, index=True)
    room_id = Column(Integer, ForeignKey("rooms.id"))
    customer_name = Column(String(255))
    customer_phone = Column(String(50), nullable=True)
    start_time = Column(DateTime)
    end_time = Column(DateTime)
    status = Column(String(50), default="Pending")  # Pending, Active, Completed, Cancelled
    payment_status = Column(String(50), default="Unpaid")  # Unpaid, Paid, Partially Paid
    payment_note = Column(String(255), nullable=True)
    total_price = Column(Float, default=0.0)
    created_at = Column(DateTime, default=datetime.datetime.utcnow)

    room = relationship("Room", back_populates="bookings")
