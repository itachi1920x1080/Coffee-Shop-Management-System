from sqlalchemy import Column, Integer, String
from sqlalchemy.orm import relationship

from app.db.database import Base
from app.models.sync_mixin import SyncMetadataMixin


class Category(SyncMetadataMixin, Base):
    __tablename__ = "categories"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(50), unique=True, index=True, nullable=False)
    description = Column(String(255), nullable=True)
    icon = Column(String(10), nullable=True)
    status = Column(String(20), default="Active")

    menus = relationship("Menu", back_populates="category")
