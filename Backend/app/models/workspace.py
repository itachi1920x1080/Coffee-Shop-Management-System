from sqlalchemy import Column, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import relationship

from app.db.database import Base
from app.models.sync_mixin import SyncMetadataMixin


class Building(SyncMetadataMixin, Base):
    __tablename__ = "buildings"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(100), unique=True, nullable=False)

    floors = relationship("Floor", back_populates="building", cascade="all, delete-orphan")


class Floor(SyncMetadataMixin, Base):
    __tablename__ = "floors"
    __table_args__ = (UniqueConstraint("building_id", "number", name="uq_floors_building_number"),)

    id = Column(Integer, primary_key=True, index=True)
    building_id = Column(Integer, ForeignKey("buildings.id", ondelete="CASCADE"), nullable=False)
    number = Column(Integer, nullable=False)
    name = Column(String(100), nullable=False)

    building = relationship("Building", back_populates="floors")


class SofaArea(SyncMetadataMixin, Base):
    __tablename__ = "sofa_areas"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(100), unique=True, nullable=False)
    floor = Column(String(50), nullable=False, default="Ground Floor")
    capacity = Column(Integer, nullable=False, default=4)
    status = Column(String(20), nullable=False, default="Available")
