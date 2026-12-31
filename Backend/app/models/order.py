from datetime import datetime, timezone

from sqlalchemy import Column, DateTime, Float, ForeignKey, Integer, String
from sqlalchemy.orm import relationship

from app.db.database import Base
from app.models.sync_mixin import SyncMetadataMixin, new_uuid, utcnow


class Order(SyncMetadataMixin, Base):
    __tablename__ = "orders"

    id = Column(Integer, primary_key=True, index=True)
    order_number = Column(String(50), unique=True, index=True, nullable=False)
    table_id = Column(Integer, ForeignKey("tables.id"), nullable=True)
    customer_id = Column(Integer, ForeignKey("customers.id"), nullable=True)
    booking_id = Column(Integer, ForeignKey("bookings.id"), nullable=True)
    subtotal_amount = Column(Float, default=0.0, nullable=False)
    discount_amount = Column(Float, default=0.0, nullable=False)
    promotion_code = Column(String(50), nullable=True)
    total_amount = Column(Float, default=0.0)
    status = Column(String(20), default="Pending")  # Pending, Paid, Cancelled
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))

    # Relationships
    items = relationship("OrderItem", back_populates="order", cascade="all, delete-orphan")
    table = relationship("Table")
    customer = relationship("Customer")
    booking = relationship("Booking")
    payment = relationship("Payment", back_populates="order", uselist=False)
    inventory_deductions = relationship(
        "OrderInventoryDeduction",
        back_populates="order",
        cascade="all, delete-orphan",
    )

    @property
    def item_discount_amount(self):
        return round(sum(item.discount_amount or 0.0 for item in self.items), 2)


class OrderItem(Base):
    __tablename__ = "order_items"

    id = Column(Integer, primary_key=True, index=True)
    uuid = Column(String(36), unique=True, index=True, nullable=False, default=new_uuid)
    order_id = Column(Integer, ForeignKey("orders.id"), nullable=False)
    menu_id = Column(Integer, ForeignKey("menu.id"), nullable=False)
    quantity = Column(Integer, nullable=False, default=1)
    subtotal = Column(Float, nullable=False)  # quantity * menu_item_price
    discount_amount = Column(Float, nullable=False, default=0.0, server_default="0")
    discount_name = Column(String(100), nullable=True)
    discount_type = Column(String(20), nullable=True)
    discount_value = Column(Float, nullable=True)
    discount_unit = Column(String(12), nullable=True)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)
    sync_status = Column(String(20), nullable=False, default="synced", server_default="synced")
    last_synced_at = Column(DateTime(timezone=True), nullable=True)

    # Relationships
    order = relationship("Order", back_populates="items")
    menu = relationship("Menu")

    @property
    def discounted_subtotal(self):
        return round(max(0.0, self.subtotal - (self.discount_amount or 0.0)), 2)

    @property
    def original_unit_price(self):
        return round(self.subtotal / self.quantity, 2) if self.quantity else 0.0

    @property
    def discounted_unit_price(self):
        return round(self.discounted_subtotal / self.quantity, 2) if self.quantity else 0.0
