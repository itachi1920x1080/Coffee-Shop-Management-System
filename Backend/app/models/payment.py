from datetime import datetime, timezone

from sqlalchemy import Column, DateTime, Float, ForeignKey, Integer, String
from sqlalchemy.orm import relationship

from app.db.database import Base
from app.models.sync_mixin import new_uuid, utcnow


class Payment(Base):
    __tablename__ = "payments"

    id = Column(Integer, primary_key=True, index=True)
    uuid = Column(String(36), unique=True, index=True, nullable=False, default=new_uuid)
    order_id = Column(Integer, ForeignKey("orders.id"), nullable=False, unique=True)
    exchange_rate = Column(Float, nullable=False)
    amount_received = Column(Float, nullable=False)
    payment_currency = Column(String(10), nullable=False)  # 'USD' or 'KHR'
    change_usd = Column(Float, nullable=False)
    change_khr = Column(Float, nullable=False)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    updated_at = Column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)
    sync_status = Column(String(20), nullable=False, default="synced", server_default="synced")
    last_synced_at = Column(DateTime(timezone=True), nullable=True)

    order = relationship("Order", back_populates="payment")
