import datetime

from sqlalchemy import Column, DateTime, Float, ForeignKey, Integer, String
from sqlalchemy.orm import relationship

from app.db.database import Base
from app.models.sync_mixin import SyncMetadataMixin, new_uuid


class Inventory(SyncMetadataMixin, Base):
    __tablename__ = "inventory"

    id = Column(Integer, primary_key=True, index=True)
    item_name = Column(String(255), index=True)
    category = Column(String(255), index=True)
    quantity = Column(Float, default=0.0)
    unit = Column(String(50))  # e.g., kg, liters, pcs
    min_stock_level = Column(Float, default=5.0)
    last_updated = Column(
        DateTime,
        default=datetime.datetime.utcnow,
        onupdate=datetime.datetime.utcnow,
    )

    # Relationships
    logs = relationship("InventoryLog", back_populates="inventory", cascade="all, delete-orphan")
    recipe_items = relationship("MenuRecipeItem", back_populates="inventory")


class InventoryLog(Base):
    __tablename__ = "inventory_logs"

    id = Column(Integer, primary_key=True, index=True)
    uuid = Column(String(36), unique=True, index=True, nullable=False, default=new_uuid)
    inventory_id = Column(Integer, ForeignKey("inventory.id", ondelete="CASCADE"), index=True)
    action = Column(String(50))  # e.g., 'add', 'deduct', 'restore'
    amount = Column(Float)
    previous_quantity = Column(Float)
    new_quantity = Column(Float)
    performed_by = Column(String(255))
    created_at = Column(DateTime, default=datetime.datetime.utcnow)
    sync_status = Column(String(20), nullable=False, default="synced", server_default="synced")
    last_synced_at = Column(DateTime(timezone=True), nullable=True)

    # Relationships
    inventory = relationship("Inventory", back_populates="logs")
