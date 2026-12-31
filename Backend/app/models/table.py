from sqlalchemy import Column, Integer, String

from app.db.database import Base
from app.models.sync_mixin import SyncMetadataMixin


class Table(SyncMetadataMixin, Base):
    __tablename__ = "tables"

    id = Column(Integer, primary_key=True, index=True)
    number = Column(String(20), unique=True, index=True, nullable=False)
    capacity = Column(Integer, nullable=False)
    status = Column(String(20), default="Available")  # Available, Occupied, Reserved
    floor = Column(String(50), default="Ground Floor")
