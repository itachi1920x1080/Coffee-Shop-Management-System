from datetime import datetime, timezone
import uuid

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import relationship

from app.db.database import Base


def _utcnow():
    return datetime.now(timezone.utc)


def _uuid_str():
    return str(uuid.uuid4())


class MenuRecipeItem(Base):
    __tablename__ = "menu_recipe_items"
    __table_args__ = (
        UniqueConstraint("menu_id", "inventory_id", name="uq_menu_recipe_menu_inventory"),
        CheckConstraint("quantity_required > 0", name="ck_menu_recipe_quantity_positive"),
    )

    id = Column(Integer, primary_key=True, index=True)
    uuid = Column(String(36), unique=True, index=True, nullable=False, default=_uuid_str)
    menu_id = Column(Integer, ForeignKey("menu.id", ondelete="CASCADE"), nullable=False, index=True)
    inventory_id = Column(Integer, ForeignKey("inventory.id", ondelete="RESTRICT"), nullable=False, index=True)
    quantity_required = Column(Float, nullable=False)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow)
    sync_status = Column(String(20), nullable=False, default="synced", server_default="synced")
    last_synced_at = Column(DateTime(timezone=True), nullable=True)
    last_synced_hash = Column(String(64), nullable=True)

    menu = relationship("Menu", back_populates="recipe_items")
    inventory = relationship("Inventory", back_populates="recipe_items")


class OrderInventoryDeduction(Base):
    __tablename__ = "order_inventory_deductions"
    __table_args__ = (
        UniqueConstraint("order_id", "inventory_id", name="uq_order_inventory_deduction"),
        CheckConstraint("quantity_deducted > 0", name="ck_order_inventory_deduction_positive"),
    )

    id = Column(Integer, primary_key=True, index=True)
    uuid = Column(String(36), unique=True, index=True, nullable=False, default=_uuid_str)
    order_id = Column(Integer, ForeignKey("orders.id", ondelete="CASCADE"), nullable=False, index=True)
    inventory_id = Column(Integer, ForeignKey("inventory.id", ondelete="RESTRICT"), nullable=False, index=True)
    quantity_deducted = Column(Float, nullable=False)
    restored = Column(Boolean, nullable=False, default=False, server_default="false")
    created_at = Column(DateTime, nullable=False, default=_utcnow)
    restored_at = Column(DateTime, nullable=True)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow)
    sync_status = Column(String(20), nullable=False, default="synced", server_default="synced")
    last_synced_at = Column(DateTime(timezone=True), nullable=True)

    order = relationship("Order", back_populates="inventory_deductions")
    inventory = relationship("Inventory")


class SystemSetting(Base):
    __tablename__ = "system_settings"

    key = Column(String(100), primary_key=True)
    value = Column(String(255), nullable=False)
    updated_at = Column(DateTime, nullable=False, default=_utcnow, onupdate=_utcnow)
    sync_status = Column(String(20), nullable=False, default="synced", server_default="synced")
    last_synced_at = Column(DateTime(timezone=True), nullable=True)
    last_synced_hash = Column(String(64), nullable=True)
